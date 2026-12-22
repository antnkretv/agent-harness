"""Core doctor checks, keyed by their names in core/doctor.json."""

import os
import shlex
import shutil
import subprocess
import sys
from collections.abc import Callable, Iterable, Iterator, Mapping
from pathlib import Path
from typing import Any

from ..api.types import Finding
from ..config import machine
from ..config.effective import Config
from ..config.project import read_lock
from ..context import git
from ..context.masks import matching
from ..gates import gates
from ..lib import yaml
from ..lib.json_schema import describe
from ..messages import msg
from ..names import AGENTS, ENVIRONMENTS, TOOLS
from ..refusal import Refusal
from ..registry import calls
from ..registry.declarations import Owner
from . import release
from .eject import differing

Check = Callable[[Config], Iterable[str | Finding]]


def finding(rule: str, text: str, *, fix: str | None = None, path: str | None = None) -> Finding:
    """Builds a finding of a doctor check."""
    result: Finding = {"ruleId": rule, "message": {"text": text}}
    if path:
        result["locations"] = [{"physicalLocation": {"artifactLocation": {"uri": path}}}]
    if fix:
        result["properties"] = {"fix": fix}
    return result


def _version(config: Config) -> Iterator[str | Finding]:
    running = config.registry.release.dir
    if release.checksum(running) != read_lock(config.project, running)["sha256"]:
        yield finding("core/version", msg("release_sum_differs", running.name),
                      fix="ah install")
    own = Path(sys.argv[0]).resolve()
    found = (shutil.which("ah", path=directory) for directory in os.get_exec_path())
    for path in dict.fromkeys(Path(item).resolve() for item in found if item):
        if path != own:
            yield msg("other_ah", path)


def _lock(config: Config) -> Iterator[str]:
    try:
        lock = read_lock(config.project, config.registry.release.dir)
    except Refusal as refusal:
        yield str(refusal)
        return
    schema = config.layer("project").get("schema")
    if schema is not None and lock["schema"] != schema:
        yield msg("schema_differs", lock["schema"], schema)


# --- config ---

def _scenarios(config: Config, kind: str, directory: str) -> Iterator[str]:
    # Путь со схемой URL - внешний источник, его сверяет только роль tester.
    if "://" in directory:
        return
    base = config.project.workdir / directory
    if not base.is_dir():
        yield msg("scenarios_missing", kind, directory)
        return
    for file in sorted(base.glob("*.yaml")):
        try:
            problems = config.registry.release.schemas.check(yaml.load(file.read_text(encoding="utf-8")), "scenario")
        except (OSError, ValueError) as error:
            problems = [("", str(error))]
        if problems:
            yield f"{directory}/{file.name}: {describe(problems)}"


def _test_kinds(config: Config) -> Iterator[str]:
    for kind, data in (config.values.at(("tests", "kinds")) or {}).items():
        agent = data.get("agent", {})
        if agent:
            yield from _scenarios(config, kind, agent["scenarios"])
        for section, names in ((ENVIRONMENTS, [data["env"]] if "env" in data else []), (TOOLS, agent.get("tools", []))):
            known = config.values.at((section,)) or {}
            yield from (msg("scenario_name_unknown", kind, section, name) for name in names if name not in known)


def _config(config: Config) -> Iterator[str]:
    yield from config.problems
    if config.problems:
        return
    labels: set[str] = set()
    broken = set()
    for owner in config.owners.values():
        try:
            labels.update(owner.data["labels"])
        except Refusal as refusal:
            broken.add(owner.id)
            yield str(refusal)
    for name, entry in config.checks().items():
        if name.partition("/")[0] in broken:
            continue
        gate = gates.find(config, name)
        if gate is None and entry != "off":
            yield msg("check_no_owner", name)
        if gate and (text := gate.problem()):
            yield text
        on = entry.get("on", []) if isinstance(entry, dict) else []
        yield from (msg("check_no_label", name, label) for label in ([on] if isinstance(on, str) else on)
                    if label not in labels)
    yield from _test_kinds(config)


def _layers(config: Config) -> Iterable[str]:
    return config.violations


def _mode(config: Config) -> Iterator[str]:
    yield from (msg("module_wrong_mode", module.id, config.mode) for module in config.enabled.values()
                if not module.works_in(config.mode))


# --- модули ---

def required_modules(config: Config) -> Iterator[str]:
    """Names required slots without an extension and counts outside of the limits."""
    for module in config.registry.release.modules.values():
        limits = module.data["extensions"]
        count = len(config.of(module.id))
        least = limits["min"] if module.data.get("required") or module.id in config.enabled else 0
        if count < least:
            yield msg("module_needs_extension", module.id, module.id)
        if module.limit is not None and count > module.limit:
            yield msg("module_extension_limit", module.id, count, module.limit)


def owners(config: Config) -> list[Owner]:
    """Returns enabled modules that work in the install mode and their extensions."""
    return [owner for module in config.enabled.values() if module.works_in(config.mode)
            for owner in (module, *{extension.id: extension for extension in config.of(module.id)}.values())]


def _requires(config: Config) -> Iterator[str]:
    for owner in owners(config):
        for action in owner.data.get("requires", []):
            name, _, short_action = action.partition(".")
            module = config.active(name)
            if module is None:
                yield msg("requires_module", owner.id, action, name)
            elif short_action not in module.actions or calls.provider(config, module, short_action) is None:
                yield msg("requires_action", owner.id, action)


def _sound(config: Config, names: Iterable[str]) -> list[gates.Gate]:
    """Returns gates by id; a broken owner and a wrong checks entry are findings of core/config."""
    broken = config.owners.keys() - {owner.id for owner in config.sound_owners()}
    return [gate for name in names if name.partition("/")[0] not in broken
            and (gate := gates.find(config, name)) and not gate.problem()]


def _enabled(config: Config) -> list[gates.Gate]:
    return _sound(config, (name for name, entry in config.checks().items() if entry != "off"))


def _accepted(config: Config) -> Iterable[gates.Gate]:
    """Returns gates that work without a checks entry and gates turned on in the config."""
    turned_off = {name for name, entry in config.checks().items() if entry == "off"}
    found = _sound(config, (name for name in config.always() if name not in turned_off))
    return {gate.id: gate for gate in [*found, *_enabled(config)]}.values()


def _capabilities(config: Config) -> Iterator[str]:
    needed = [gate for gate in _accepted(config) if gate.spec.get("requires")]
    for agent in config.of(AGENTS):
        events = agent.data.get("capabilities", {}).get("hooks", {}).get("events", {})
        for gate in needed:
            missing = [event for event in gate.spec["requires"] if event not in events]
            fallback = any(source in events or source in agent.actions for source in gate.spec.get("fallback", []))
            if missing and not fallback:
                yield msg("gate_skipped", gate.id, agent.id, ", ".join(missing))


# --- гейты ---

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


def _preset_gates(config: Config) -> Iterator[Finding]:
    # Имя пресета в конфиг не пишется: проект на самом малом пресете, который покрывает его гейты.
    entries = config.checks()
    presets = preset_gates(owners(config))
    known = {gate for names in presets.values() for gate in names}
    chosen = known & entries.keys()
    fitting = [names for names in presets.values() if chosen <= names.keys()]
    if chosen and fitting:
        for gate in min(fitting, key=len):
            if gate not in entries:
                yield finding("core/preset-gates", msg("preset_gate_missing", gate))


def _gate_coverage(config: Config) -> Iterator[str]:
    files = git.files(config.project.workdir)
    for gate in _enabled(config):
        if gate.paths is not None and not matching(files, gate.paths):
            yield msg("gate_no_files", gate.id, ", ".join(gate.paths))


def _baseline_format(config: Config) -> Iterator[str]:
    yield from (msg("baseline_exit_code", gate.id) for gate in
                _enabled(config) if gate.entry.get("baseline") and gate.spec["format"] == "exit-code")


def _program(command: str) -> str | None:
    """Returns the program of a shell command; None when the command cannot be split."""
    try:
        words = shlex.split(command)
    except ValueError:
        return None
    return next((word.lstrip("(") for word in words if "=" not in word), None)


def _starts(program: str, directory: Path) -> bool:
    if (machine.cache() / "tools" / program).is_dir() or shutil.which(program):
        return True
    if sys.platform == "win32":
        return (directory / program).exists()
    # Встроенные команды оболочки и пути от каталога гейта знает только оболочка.
    return subprocess.run(["sh", "-c", 'command -v "$1"', "sh", program], cwd=directory if directory.is_dir() else None,
                          capture_output=True, check=False).returncode == 0


def _gate_tools(config: Config) -> Iterator[str]:
    commands = [(f"gate {gate.id}", command, directory) for gate in _enabled(config) if not gate.is_python
                for command, directory in gates.commands(config, gate)]
    commands += [(f"tests.kinds.{kind}", data["run"], config.project.workdir) for kind, data in
                 (config.values.at(("tests", "kinds")) or {}).items() if "run" in data]
    for owner, command, directory in commands:
        program = _program(command)
        if program and not _starts(program, directory):
            yield msg("program_missing", owner, program)


# --- файлы проекта ---

def _ejected(config: Config) -> Iterator[Finding]:
    for copy, _ in differing(config):
        path = copy.relative_to(config.project.root).as_posix()
        yield finding("core/ejected", msg("ejected_differs"), path=path)


def _secrets(config: Config) -> Iterator[Finding]:
    for entry in config.entries:
        for owner in (entry.extension, entry.extension.module):
            for name in config.missing(owner, entry.prefix):
                key = ".".join((*entry.prefix, name))
                if owner.settings[name].get("secret"):
                    yield finding("core/secrets", msg("setting_unset", key), fix=f"ah config set {key}")
                else:
                    yield finding("core/config", f"{key} {msg('is_required')}")


CHECKS: dict[str, Check] = {
    "version": _version, "lock": _lock, "config": _config, "layers": _layers, "mode": _mode,
    "required-modules": required_modules, "capabilities": _capabilities, "requires": _requires,
    "preset-gates": _preset_gates, "gate-coverage": _gate_coverage, "baseline-format": _baseline_format,
    "gate-tools": _gate_tools, "ejected": _ejected, "secrets": _secrets,
}

WITHOUT_CONFIG = ("version", "lock", "config")
"""Checks that work with a broken config."""
