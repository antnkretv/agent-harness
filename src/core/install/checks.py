"""Core doctor checks, keyed by their names in core/doctor.json."""

import os
import shlex
import shutil
import subprocess
import sys
from collections.abc import Callable, Iterable, Iterator, Mapping
from pathlib import Path
from typing import Any

from ..acceptance import gates
from ..api.types import Finding
from ..config import machine
from ..config.effective import Config
from ..config.project import read_lock
from ..context import git, rules, texts
from ..context.masks import matching
from ..lib import yaml
from ..names import AGENTS, ENVIRONMENTS, TOOLS
from ..refusal import Refusal
from ..registry import calls
from ..registry.declarations import Owner
from ..registry.typecheck import problem, short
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
    if release.checksum(running) != read_lock(config.project, running / "core" / "schemas")["sha256"]:
        yield finding("core/version", f"the cached kit {running.name} differs from the sum in .ah/lock.json",
                      fix="ah install")
    own = Path(sys.argv[0]).resolve()
    found = (shutil.which("ah", path=directory) for directory in os.get_exec_path())
    for path in dict.fromkeys(Path(item).resolve() for item in found if item):
        if path != own:
            yield f"another ah is in PATH: {path}"


def _lock(config: Config) -> Iterator[str]:
    try:
        lock = read_lock(config.project, config.registry.release.dir / "core" / "schemas")
    except Refusal as refusal:
        yield str(refusal)
        return
    schema = next(layer.data for layer in config.layers if layer.source == "project").get("schema")
    if schema is not None and lock["schema"] != schema:
        yield f"schema {lock['schema']} of .ah/lock.json differs from schema {schema} of .ah/config.yaml"


# --- config ---

def _scenarios(config: Config, kind: str, directory: str) -> Iterator[str]:
    # Путь со схемой URL - внешний источник, его сверяет только роль tester.
    if "://" in directory:
        return
    base = config.project.workdir / directory
    if not base.is_dir():
        yield f"tests.kinds.{kind}.agent.scenarios: directory {directory} does not exist"
        return
    for file in sorted(base.glob("*.yaml")):
        try:
            problems = config.registry.release.schemas.check(yaml.load(file.read_text(encoding="utf-8")), "scenario")
        except (OSError, ValueError) as error:
            problems = [("", str(error))]
        yield from (f"{directory}/{file.name}: {path} {text}".replace(":  ", ": ") for path, text in problems[:1])


def _test_kinds(config: Config) -> Iterator[str]:
    for kind, data in (config.values.at(("tests", "kinds")) or {}).items():
        agent = data.get("agent", {})
        if agent:
            yield from _scenarios(config, kind, agent["scenarios"])
        for section, names in ((ENVIRONMENTS, [data["env"]] if "env" in data else []), (TOOLS, agent.get("tools", []))):
            known = config.values.at((section,)) or {}
            yield from (f"tests.kinds.{kind}: {section} has no {name}" for name in names if name not in known)


def _workflow_section(config: Config, workflow: Owner, section: Mapping[str, Any]) -> Iterator[str]:
    key = f"workflows.{workflow.id}"
    steps = {step["id"]: step for step in workflow.data["steps"]}
    for part in ("steps", "before", "after"):
        yield from (f"{key}.{part}.{name}: the workflow has no such step" for name in section.get(part, {})
                    if name not in steps)
    for step, settings in section.get("steps", {}).items():
        for reviewer in settings.get("reviewers", []):
            name = reviewer if "/" in reviewer else f"{workflow.id}/{reviewer}"
            if not texts.find(config, "prompt", name):
                yield f"{key}.steps.{step}.reviewers: no prompt {name}"
    declared = workflow.data.get("inputs", {})
    for name, value in section.get("inputs", {}).items():
        spec = declared.get(name)
        allowed = spec.get("enum") if isinstance(spec, dict) else None
        if spec is None:
            yield f"{key}.inputs.{name}: the workflow has no such input"
        elif allowed and value not in allowed:
            yield f"{key}.inputs.{name} must be one of {', '.join(allowed)}"
    for name, value in section.get("settings", {}).items():
        setting = workflow.settings.get(name)
        text = problem(value, short(setting["type"]), f"{key}.settings.{name}") if setting else \
            f"{key}.settings.{name}: the workflow has no such setting"
        if text:
            yield text


def _config(config: Config) -> Iterator[str]:
    yield from config.problems
    if config.problems:
        return
    workflows = {}
    for name in config.registry.workflow_dirs():
        try:
            workflows[name] = config.registry.workflow(name)
        except Refusal as refusal:
            yield str(refusal)
    broken = config.registry.workflow_dirs().keys() - workflows.keys()
    steps = {step["id"] for workflow in workflows.values() for step in workflow.data["steps"]}
    for name, entry in (config.values.at(("checks",)) or {}).items():
        if name.partition("/")[0] in broken:
            continue
        gate = gates.find(config, name)
        if gate is None and entry != "off":
            yield f"checks.{name}: no enabled owner has this gate"
        if gate and (text := gate.problem()):
            yield text
        on = entry.get("on", []) if isinstance(entry, dict) else []
        yield from (f"checks.{name}.on: no workflow has step {step}" for step in ([on] if isinstance(on, str) else on)
                    if step not in steps)
    yield from _test_kinds(config)
    for layer in config.layers:
        for name, section in layer.data.get("workflows", {}).items():
            if name in workflows:
                yield from _workflow_section(config, workflows[name], section)
            elif name not in broken:
                yield f"workflows.{name}: no such workflow"


def _layers(config: Config) -> Iterable[str]:
    return config.violations


def _mode(config: Config) -> Iterator[str]:
    yield from (f"module {module.id} does not work in install mode {config.mode}" for module in config.enabled.values()
                if not module.works_in(config.mode))


# --- модули ---

def required_modules(config: Config) -> Iterator[str]:
    """Names required slots without an extension and counts outside of the limits."""
    for module in config.registry.release.modules.values():
        limits = module.data["extensions"]
        count = len(config.of(module.id))
        least = limits["min"] if module.data.get("required") or module.id in config.enabled else 0
        if count < least:
            yield f"module {module.id} needs an extension. Add section {module.id} to .ah/config.yaml"
        if module.limit is not None and count > module.limit:
            yield f"module {module.id} has {count} extensions, the limit is {module.limit}"


def _available(config: Config, name: str) -> bool:
    module = config.enabled.get(name)
    return module is not None and module.works_in(config.mode)


def input_needs(config: Config, workflow: Owner, given: Mapping[str, Any] | None = None) -> Iterator[str]:
    """Names workflow input values that need a module which is missing or off in the install mode."""
    configured = config.values.at(("workflows", workflow.id, "inputs")) or {}
    for name, spec in workflow.data.get("inputs", {}).items():
        if isinstance(spec, dict):
            value = {**configured, **(given or {})}.get(name, spec.get("default"))
            module = spec.get("needs", {}).get(value)
            if module and not _available(config, module):
                yield f"input {name}={value} of workflow {workflow.id} needs module {module}"


def owners(config: Config) -> list[Owner]:
    """Returns enabled modules that work in the install mode and their extensions."""
    return [owner for module in config.enabled.values() if module.works_in(config.mode)
            for owner in (module, *dict((extension.id, extension) for extension in config.of(module.id)).values())]


def _requires(config: Config) -> Iterator[str]:
    for owner in owners(config):
        for action in owner.data.get("requires", []):
            name, _, short_action = action.partition(".")
            module = config.enabled.get(name)
            if not _available(config, name) or module is None:
                yield f"{owner.id} requires {action}, module {name} is not enabled"
            elif short_action not in module.actions or calls.provider(config, module, short_action) is None:
                yield f"{owner.id} requires {action}, no enabled extension has it"


def _workflows(config: Config) -> Iterator[Owner]:
    """Iterates over valid workflows; invalid ones are findings of the config check."""
    for name in config.registry.workflow_dirs():
        try:
            yield config.registry.workflow(name)
        except Refusal:
            continue


def _accepted(config: Config) -> Iterator[gates.Gate]:
    """Returns gates of workflow acceptance and gates turned on in the config."""
    names = [item if isinstance(item, str) else item["gate"] for workflow in _workflows(config)
             for step in workflow.data["steps"] for item in step.get("acceptance", [])]
    turned_off = {name for name, entry in (config.values.at(("checks",)) or {}).items() if entry == "off"}
    found = [gate for name in names if name != "checks" and name not in turned_off
             and (gate := gates.find(config, name))]
    return iter({gate.id: gate for gate in [*found, *gates.enabled(config)]}.values())


def _capabilities(config: Config) -> Iterator[str]:
    needed = [gate for gate in _accepted(config) if gate.spec.get("requires")]
    for agent in config.of(AGENTS):
        events = agent.data.get("capabilities", {}).get("hooks", {}).get("events", {})
        for gate in needed:
            missing = [event for event in gate.spec["requires"] if event not in events]
            fallback = any(source in events or source in agent.actions for source in gate.spec.get("fallback", []))
            if missing and not fallback:
                yield f"gate {gate.id} is skipped with {agent.id}: the agent does not send {', '.join(missing)}"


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
    entries = config.values.at(("checks",)) or {}
    presets = preset_gates(owners(config))
    known = {gate for names in presets.values() for gate in names}
    chosen = known & entries.keys()
    fitting = [names for names in presets.values() if chosen <= names.keys()]
    if chosen and fitting:
        for gate in min(fitting, key=len):
            if gate not in entries:
                yield finding("core/preset-gates", f"preset gate {gate} is not in checks. Add it or set it to off")


def _gate_coverage(config: Config) -> Iterator[str]:
    files = git.files(config.project.workdir)
    for gate in gates.enabled(config):
        if gate.paths is not None and not matching(files, gate.paths):
            yield f"gate {gate.id} covers no files: {', '.join(gate.paths)}"


def _baseline_format(config: Config) -> Iterator[str]:
    yield from (f"checks.{gate.id}: baseline compares findings, format exit-code has none" for gate in
                gates.enabled(config) if gate.entry.get("baseline") and gate.spec["format"] == "exit-code")


def _program(command: str) -> str | None:
    """Returns the program of a shell command; None when the command cannot be split."""
    try:
        words = shlex.split(command)
    except ValueError:
        return None
    return next((word for word in words if "=" not in word), None)


def _starts(program: str, directory: Path) -> bool:
    if (machine.cache() / "tools" / program).is_dir() or shutil.which(program):
        return True
    if sys.platform == "win32":
        return (directory / program).exists()
    # Встроенные команды оболочки и пути от каталога гейта знает только оболочка.
    return subprocess.run(["sh", "-c", 'command -v "$1"', "sh", program], cwd=directory if directory.is_dir() else None,
                          capture_output=True, check=False).returncode == 0


def _gate_tools(config: Config) -> Iterator[str]:
    commands = [(f"gate {gate.id}", command, directory) for gate in gates.enabled(config) if not gate.is_python
                for command, directory in gates.commands(config, gate)]
    commands += [(f"tests.kinds.{kind}", data["run"], config.project.workdir) for kind, data in
                 (config.values.at(("tests", "kinds")) or {}).items() if "run" in data]
    for owner, command, directory in commands:
        program = _program(command)
        if program and not _starts(program, directory):
            yield f"{owner}: program {program} is not in PATH"


# --- файлы проекта ---

def _ejected(config: Config) -> Iterator[Finding]:
    for copy, _ in differing(config.project.ah, config.registry.release):
        path = copy.relative_to(config.project.root).as_posix()
        yield finding("core/ejected", "differs from the kit text", path=path)


def _registry(config: Config) -> Iterator[str | Finding]:
    try:
        for path, text in rules.drift(config):
            yield finding("core/registry", text, path=path)
    except Refusal as refusal:
        yield str(refusal)


def _secrets(config: Config) -> Iterator[Finding]:
    for entry in config.entries:
        for name in config.missing(entry.extension):
            key = ".".join((*entry.prefix, name))
            if entry.extension.settings[name].get("secret"):
                yield finding("core/secrets", f"{key} is not set", fix=f"ah config set {key}")
            else:
                yield finding("core/config", f"{key} is required")


CHECKS: dict[str, Check] = {
    "version": _version, "lock": _lock, "config": _config, "layers": _layers, "mode": _mode,
    "required-modules": required_modules, "capabilities": _capabilities, "requires": _requires,
    "preset-gates": _preset_gates, "gate-coverage": _gate_coverage, "baseline-format": _baseline_format,
    "input-needs": lambda config: (text for workflow in _workflows(config) for text in input_needs(config, workflow)),
    "gate-tools": _gate_tools, "ejected": _ejected, "registry": _registry, "secrets": _secrets,
}

WITHOUT_CONFIG = ("version", "lock", "config")
"""Checks that work with a broken config."""
