"""Functions shared by doctor checks."""

from collections.abc import Iterator
from pathlib import Path

from ..api.types import Finding
from ..config.effective import Config
from ..gates import gates
from ..registry.declarations import Owner


# advice код выхода не меняет.
def finding(rule: str, text: str, *, fix: str | None = None, path: str | None = None,
            advice: bool = False) -> Finding:
    """Builds a finding of a doctor check."""
    result: Finding = {"ruleId": rule, "message": {"text": text}}
    if path:
        result["locations"] = [{"physicalLocation": {"artifactLocation": {"uri": path}}}]
    if advice:
        result["level"] = "note"
    if fix:
        result["properties"] = {"fix": fix}
    return result


def owners(config: Config) -> list[Owner]:
    """Returns enabled modules that work in the install mode and their extensions."""
    return [owner for module in config.enabled.values() if module.works_in(config.mode)
            for owner in (module, *{extension.id: extension for extension in config.of(module.id)}.values())]


def enabled_gates(config: Config) -> list[gates.Gate]:
    """Returns gates turned on by checks entries that can run."""
    return gates.sound(config, (name for name, entry in config.checks().items() if entry != "off"))


def gate_commands(config: Config) -> Iterator[tuple[gates.Gate, str | None, str, Path]]:
    """Iterates over shell commands of enabled gates: the gate, its owner, the command and its directory."""
    for gate in enabled_gates(config):
        for command, directory in [] if gate.is_python else gates.commands(config, gate):
            yield gate, gate.owner.id if gate.owner else None, command, directory
