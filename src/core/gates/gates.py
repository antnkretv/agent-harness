"""Selection and runs of gates."""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..api.types import ApiError, GateFormat, GateInput, GateResult
from ..config.effective import Config
from ..context import git, masks
from ..journal.mask import mask
from ..messages import msg
from ..process import execute
from ..refusal import INVALID, Refusal
from ..registry import code
from ..registry.calls import acting_as
from ..registry.declarations import Owner
from ..registry.typecheck import problem, short
from .formats import parse

_ENTRY_KEYS = {"on", "baseline", "paths"}


@dataclass(frozen=True)
class Gate:
    """Gate with its checks entry; a project check has no owner."""

    id: str
    spec: Mapping[str, Any]
    owner: Owner | None = None
    entry: Mapping[str, Any] = field(default_factory=dict)

    @property
    def paths(self) -> list[str] | None:
        """Globs of covered files; None covers everything."""
        found: list[str] | None = self.entry.get("paths", self.spec.get("paths"))
        return found

    @property
    def is_python(self) -> bool:
        return self.owner is not None and self.spec["run"].endswith(".py")

    @property
    def labels(self) -> list[str]:
        """Labels of the field on."""
        found: str | list[str] = self.entry.get("on", [])
        return [found] if isinstance(found, str) else found

    def _scope(self, files: Iterable[str]) -> list[str]:
        return list(files) if self.paths is None else masks.matching(files, self.paths)

    def _params(self) -> dict[str, Any]:
        """Returns gate parameters: declared defaults under the values of the checks entry."""
        declared = self.spec.get("params", {})
        given = {name: value for name, value in self.entry.items() if name not in _ENTRY_KEYS} if self.owner else {}
        return {name: spec["default"] for name, spec in declared.items() if "default" in spec} | given

    def problem(self) -> str | None:
        """Checks globs and parameters of the checks entry."""
        wrong = masks.problem(self.paths or [])
        if wrong:
            return f"checks.{self.id}.paths: {wrong}"
        declared = self.spec.get("params", {})
        for name, value in self._params().items():
            if name not in declared:
                return msg("gate_parameter_unknown", self.id, name)
            text = problem(value, short(declared[name]["type"]), f"checks.{self.id}.{name}")
            if text:
                return text
        return None


def _owner_of(config: Config, prefix: str) -> Owner | None:
    """Returns the enabled module or extension, or the owner of a part, with this id."""
    entry = config.entry(prefix)
    if entry:
        return entry.extension
    if prefix in config.enabled:
        return config.enabled[prefix]
    return config.owners.get(prefix)


def find(config: Config, gate: str) -> Gate | None:
    """Returns a gate of an enabled owner or a project check."""
    entry = config.checks().get(gate)
    settings = entry if isinstance(entry, dict) else {}
    prefix, _, name = gate.partition("/")
    if prefix == "project":
        return Gate(gate, settings, entry=settings) if settings else None
    owner = _owner_of(config, prefix)
    spec = owner.data.get("gates", {}).get(name) if owner else None
    return Gate(gate, spec, owner, settings) if spec else None


def _enabled(config: Config) -> list[Gate]:
    """Returns gates turned on by checks entries; entries of unknown gates are left to doctor."""
    return [gate for name, entry in config.checks().items() if entry != "off" and (gate := find(config, name))]


def sound(config: Config, names: Iterable[str]) -> list[Gate]:
    """Returns gates by id; a broken owner and a wrong checks entry are findings of core/config."""
    broken = config.owners.keys() - {owner.id for owner in config.sound_owners()}
    return [gate for name in names if name.partition("/")[0] not in broken
            and (gate := find(config, name)) and not gate.problem()]


def working(config: Config) -> list[Gate]:
    """Returns gates turned on by checks entries and gates that work without one."""
    checks = config.checks()
    return sound(config, dict.fromkeys(name for name in (*config.always(), *checks) if checks.get(name) != "off"))


def commands(config: Config, gate: Gate) -> list[tuple[str, Path]]:
    """Returns the commands of a gate with their directories: one per enabled app of a settings command."""
    workdir = config.project.workdir
    name = gate.spec["run"].removeprefix("settings.")
    if name == gate.spec["run"] or gate.owner is None:
        return [(gate.spec["run"], workdir)]
    entries = [entry for entry in config.entries if entry.extension.id == gate.owner.id]
    found = [config.values.at(entry.prefix) for entry in entries]
    directory = gate.spec.get("cwd", "").removeprefix("settings.")
    return [(values[name], workdir / values.get(directory, ".")) for values in found if values.get(name)]


def _run_python(gate: Gate, files: list[str], base: str) -> GateResult:
    assert gate.owner is not None
    data: GateInput = {"gate": gate.id, "files": files, "base": base, "params": gate._params()}
    try:
        with acting_as(gate.owner.id):
            result: GateResult = code.file(gate.owner, gate.owner.dir / gate.spec["run"]).gate(data)
    except (ApiError, Refusal) as error:
        return {"gate": gate.id, "status": "error", "cause": str(error)}
    except Exception as error:
        return {"gate": gate.id, "status": "error", "cause": msg("gate_code_failed", code.failure(error))}
    wrong = problem(result, GateResult)
    return {"gate": gate.id, "status": "error", "cause": msg("gate_result_invalid", wrong)} if wrong else result


def _run_command(config: Config, gate: Gate) -> GateResult:
    format_: GateFormat = gate.spec["format"]
    found = commands(config, gate)
    if not found:
        name = gate.spec["run"].removeprefix("settings.")
        return {"gate": gate.id, "status": "error", "cause": msg("gate_command_unset", name)}
    results = []
    for command, directory in found:
        done = execute(command, cwd=str(directory))
        # До разбора: находка хранит только хвост вывода, и обрезанное значение маска не узнает.
        output = mask(done.output, config.secret_values())
        results.append(parse(gate.id, format_, output, done.code, gate.spec.get("pattern"),
                             root=config.project.workdir, directory=directory))
    errored = next((result for result in results if result["status"] == "error"), None)
    if errored:
        return errored
    findings = [finding for result in results if result["status"] == "failure" for finding in result["findings"]]
    return {"gate": gate.id, "status": "failure", "findings": findings} if findings else results[0]


def run(config: Config, ids: Iterable[str] | None = None, *, on: str | None = None,
        files: Iterable[str] | None = None) -> list[GateResult]:
    """Runs gates by id, or the enabled ones whose paths cover the changed files."""
    if ids is None:
        gates = _enabled(config)
    else:
        gates = []
        for name in ids:
            gate = find(config, name)
            if gate is None:
                raise Refusal(INVALID, msg("gate_unknown", name))
            gates.append(gate)
    gates = [gate for gate in gates if on is None or on in gate.labels]
    for gate in gates:
        wrong = gate.problem()
        if wrong:
            raise Refusal(INVALID, wrong)
    workdir = config.project.workdir
    base = ""
    if any(gate.is_python for gate in gates) or (files is None and ids is None and gates):
        base = git.branch_point(workdir, git.base_branch(config))
    known = list(files) if files is not None else git.changed(workdir, base) if base else []
    results = []
    for gate in gates:
        scope = gate._scope(known)
        if ids is None and gate.paths is not None and not scope:
            continue
        results.append(_run_python(gate, scope, base) if gate.is_python else _run_command(config, gate))
    return results
