"""Core doctor checks, keyed by their names in core/doctor.json."""

import os
import shutil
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
from ..messages import msg
from ..process import missing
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

def _config(config: Config) -> Iterator[str]:
    yield from config.problems
    if config.problems:
        return
    labels = {label for owner in owners(config) for label in owner.data.get("labels", [])}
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
        yield from (msg("check_no_label", name, label) for label in (gate.labels if gate else [])
                    if label not in labels)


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


def _enabled(config: Config) -> list[gates.Gate]:
    return gates.sound(config, (name for name, entry in config.checks().items() if entry != "off"))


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


def _gate_tools(config: Config) -> Iterator[str]:
    for gate in _enabled(config):
        for command, directory in [] if gate.is_python else gates.commands(config, gate):
            if program := missing(command, directory):
                yield msg("program_missing", f"gate {gate.id}", program)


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
    "required-modules": required_modules, "requires": _requires,
    "preset-gates": _preset_gates, "gate-coverage": _gate_coverage, "baseline-format": _baseline_format,
    "gate-tools": _gate_tools, "ejected": _ejected, "secrets": _secrets,
}

WITHOUT_CONFIG = ("version", "lock", "config")
"""Checks that work with a broken config."""
