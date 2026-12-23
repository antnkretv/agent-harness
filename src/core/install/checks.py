"""Functions shared by doctor checks and commands."""

from collections.abc import Iterable, Iterator, Mapping
from typing import Any

from ..api.types import Finding, FindingProperties, Severity
from ..config.effective import Config
from ..gates import gates
from ..messages import msg
from ..registry.declarations import Owner


def finding(rule: str, text: str, *, fix: str | None = None, path: str | None = None,
            severity: Severity | None = None) -> Finding:
    """Builds a finding of a doctor check."""
    result: Finding = {"ruleId": rule, "message": {"text": text}}
    if path:
        result["locations"] = [{"physicalLocation": {"artifactLocation": {"uri": path}}}]
    properties: FindingProperties = {}
    if fix:
        properties["fix"] = fix
    if severity:
        properties["severity"] = severity
    if properties:
        result["properties"] = properties
    return result


def owners(config: Config) -> list[Owner]:
    """Returns enabled modules that work in the install mode and their extensions."""
    return [owner for module in config.enabled.values() if module.works_in(config.mode)
            for owner in (module, *{extension.id: extension for extension in config.of(module.id)}.values())]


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


def enabled_gates(config: Config) -> list[gates.Gate]:
    """Returns gates turned on by checks entries that can run."""
    return gates.sound(config, (name for name, entry in config.checks().items() if entry != "off"))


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
