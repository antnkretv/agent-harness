"""Selection and runs of gates."""

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..api.types import ApiError, GateFormat, GateInput, GateResult, TextRef
from ..config.effective import Config
from ..config.programs import environment
from ..context import git, masks
from ..lib.mask import mask
from ..lib.process import execute
from ..lib.refusal import INVALID, Refusal
from ..messages import msg
from ..registry import code
from ..registry.calls import acting_as
from ..registry.declarations import Owner
from ..registry.typecheck import problem, short
from .formats import parse

_ENTRY_KEYS = {"on", "baseline", "paths"}


# У проверки проекта владельца нет.
@dataclass(frozen=True)
class Gate:
    """Gate with its checks entry."""

    id: str
    spec: Mapping[str, Any]
    owner: Owner | None = None
    entry: Mapping[str, Any] = field(default_factory=dict)

    # None - гейт смотрит все файлы.
    @property
    def paths(self) -> list[str] | None:
        """Globs of covered files."""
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

    def _scope(self, files: Iterable[str]) -> list[str]:
        return list(files) if self.paths is None else masks.matching(files, self.paths)

    def _params(self) -> dict[str, Any]:
        """Returns gate parameters: declared defaults under the values of the checks entry."""
        declared = self.spec.get("params", {})
        given = {name: value for name, value in self.entry.items() if name not in _ENTRY_KEYS} if self.owner else {}
        return {name: spec["default"] for name, spec in declared.items() if "default" in spec} | given


def find(config: Config, gate: str) -> Gate | None:
    """Returns a gate of an enabled owner or a project check."""
    entry = config.checks().get(gate)
    settings = entry if isinstance(entry, dict) else {}
    prefix, _, name = gate.partition("/")
    if prefix == "project":
        return Gate(gate, settings, entry=settings) if settings else None
    owner = config.owner(prefix)
    spec = owner.data.get("gates", {}).get(name) if owner else None
    return Gate(gate, spec, owner, settings) if spec else None


# Негодного владельца и запись checks называет core/config.
def sound(config: Config, names: Iterable[str]) -> list[Gate]:
    """Returns gates by id."""
    broken = config.owners.keys() - {owner.id for owner in config.sound_owners()}
    return [gate for name in names if name.partition("/")[0] not in broken
            and (gate := find(config, name)) and not gate.problem()]


def working(config: Config) -> list[Gate]:
    """Returns gates turned on by checks entries and gates that work without one."""
    checks = config.checks()
    return sound(config, dict.fromkeys(name for name in (*config.always(), *checks) if checks.get(name) != "off"))


def preset_gates(owners: Iterable[Owner]) -> dict[str, dict[str, Mapping[str, Any]]]:
    """Returns gates of each preset by id."""
    found: dict[str, dict[str, Mapping[str, Any]]] = {}
    for owner in owners:
        extra = [(preset, name.rpartition("/")[2]) for preset, names in owner.data.get("presets", {}).items()
                 for name in names]
        for name, spec in owner.data.get("gates", {}).items():
            presets = [*spec.get("presets", []), *(preset for preset, gate in extra if gate == name)]
            for preset in presets:
                found.setdefault(preset, {})[f"{owner.id}/{name}"] = spec
    return found


# Команда из настройки идет по разу на каждое подключенное приложение.
def commands(config: Config, gate: Gate) -> list[tuple[str, Path]]:
    """Returns the commands of a gate with their directories."""
    workdir = config.project.workdir
    name = gate.spec["run"].removeprefix("settings.")
    if name == gate.spec["run"] or gate.owner is None:
        return [(gate.spec["run"], workdir)]
    entries = [entry for entry in config.entries if entry.extension.id == gate.owner.id]
    found = [config.values.at(entry.prefix) for entry in entries]
    directory = gate.spec.get("cwd", "").removeprefix("settings.")
    return [(values[name], workdir / values.get(directory, ".")) for values in found if values.get(name)]


# context - поля, которые вызвавшая часть добавляет ко входу гейта на Python; его params сильнее записи checks.
# keep получает весь вывод команды гейта и возвращает ссылку на него. Гейт с off не идет, даже если назван.
def run(config: Config, ids: Iterable[str] | None = None, *, on: str | None = None, files: Iterable[str] | None = None,
        base: str | None = None, context: Mapping[str, Any] | None = None,
        keep: Callable[[str], TextRef] | None = None) -> list[GateResult]:
    """Runs gates by id, or the enabled ones whose paths cover the changed files."""
    if ids is None:
        gates = _enabled(config)
    else:
        gates = []
        for name in ids:
            if config.checks().get(name) == "off":
                continue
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
    point = ""
    if any(gate.is_python for gate in gates) or (files is None and ids is None and gates):
        point = git.branch_point(workdir, base or git.base_branch(config))
    known = list(files) if files is not None else git.changed(workdir, point) if point else []
    results = []
    for gate in gates:
        scope = gate._scope(known)
        if ids is None and gate.paths is not None and not scope:
            continue
        results.append(_run_python(gate, scope, point, context or {}) if gate.is_python else _run_command(config, gate, keep))
    return results


# Записи незнакомых гейтов называет doctor.
def _enabled(config: Config) -> list[Gate]:
    """Returns gates turned on by checks entries."""
    return [gate for name, entry in config.checks().items() if entry != "off" and (gate := find(config, name))]


def _run_python(gate: Gate, files: list[str], base: str, context: Mapping[str, Any]) -> GateResult:
    assert gate.owner is not None
    params = gate._params() | context.get("params", {})
    data: GateInput = {"gate": gate.id, "files": files, "base": base, "params": params}
    try:
        with acting_as(gate.owner.id):
            result: GateResult = code.file(gate.owner, gate.owner.dir / gate.spec["run"]).gate({**context, **data})
    except (ApiError, Refusal) as error:
        return {"gate": gate.id, "status": "error", "cause": str(error)}
    except Exception as error:
        return {"gate": gate.id, "status": "error", "cause": msg("gate_code_failed", code.failure(error))}
    wrong = problem(result, GateResult)
    return {"gate": gate.id, "status": "error", "cause": msg("gate_result_invalid", wrong)} if wrong else result


def _run_command(config: Config, gate: Gate, keep: Callable[[str], TextRef] | None) -> GateResult:
    format_: GateFormat = gate.spec["format"]
    found = commands(config, gate)
    if not found:
        name = gate.spec["run"].removeprefix("settings.")
        return {"gate": gate.id, "status": "error", "cause": msg("gate_command_unset", name)}
    env = environment(config, gate.owner.id if gate.owner else None)
    results, outputs = [], []
    for command, directory in found:
        done = execute(command, cwd=str(directory), env=env)
        # До разбора: находка хранит только хвост вывода, и обрезанное значение маска не узнает.
        output = mask(done.output, config.secret_values())
        outputs.append(output)
        results.append(parse(gate.id, format_, output, done.code, gate.spec.get("pattern"),
                             root=config.project.workdir, directory=directory))
    whole = _joined(gate.id, results)
    if keep:
        whole["output"] = keep("".join(outputs))
    return whole


def _joined(gate: str, results: list[GateResult]) -> GateResult:
    """Returns one result of a gate for the runs of its command."""
    errored = next((result for result in results if result["status"] == "error"), None)
    if errored:
        return errored
    findings = [finding for result in results if result["status"] == "failure" for finding in result["findings"]]
    return {"gate": gate, "status": "failure", "findings": findings} if findings else results[0]
