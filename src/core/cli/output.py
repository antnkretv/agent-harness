"""One line forms of findings and values."""

import json
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from ..api.types import Finding, GateResult
from ..config import current
from ..config.effective import Config
from ..context.texts import Part
from ..lib.mask import mask_json
from ..lib.refusal import NOT_CLEAN
from ..messages import msg

_HEAD = 60
_TAIL = 240
_ADVICE = ("note", "none")   # уровни SARIF, с которыми находка - совет


def hide(value: Any) -> Any:
    """Masks secret values in what a command prints."""
    return mask_json(value, current.load().secret_values())


def warn(text: str) -> None:
    """Prints a warning that does not change the exit code."""
    print(f"ah: {text}", file=sys.stderr)


def print_findings(findings: Sequence[Finding]) -> int:
    """Prints findings with secrets masked and returns the exit code, which advice does not change."""
    for finding in hide(findings) if findings else []:
        print(_finding_line(finding))
    return findings_code(findings)


def findings_code(findings: Sequence[Finding]) -> int:
    """Returns the exit code for findings."""
    return NOT_CLEAN if any(finding.get("level") not in _ADVICE for finding in findings) else 0


def print_check(findings: Sequence[Finding]) -> int:
    """Prints findings of ah doctor, or ok, and returns the exit code."""
    if not findings:
        print("ok")
    return print_findings(findings)


def result_lines(result: GateResult) -> list[str]:
    """Returns lines of a gate result."""
    if result["status"] == "error":
        return [msg("gate_error", result["gate"], _short(result["cause"]))]
    return [_finding_line(finding) for finding in result["findings"]] if result["status"] == "failure" else []


def print_parts(config: Config, parts: Sequence[Part]) -> None:
    """Prints pieces of an effective text, each under the path of its file."""
    root = config.project.root
    for part in parts:
        print(f"# {part.file.relative_to(root) if part.file.is_relative_to(root) else part.file}")
        print(part.text.rstrip("\n"))


def print_copied(config: Config, copy: Path) -> None:
    """Prints where the project copy of a kit text is."""
    print(msg("copied_to", copy.relative_to(config.project.root)))


def value_text(value: Any) -> str:
    """Returns a config value on one line."""
    if isinstance(value, str) and value and value == value.strip() and "\n" not in value:
        return value
    return json.dumps(value, ensure_ascii=False)


def _finding_line(finding: Finding) -> str:
    """Returns a finding as one line: check, place, message and fix command."""
    place = ""
    for location in finding.get("locations", [])[:1]:
        physical = location["physicalLocation"]
        line = physical.get("region", {}).get("startLine")
        place = f" {physical['artifactLocation']['uri']}{f':{line}' if line else ''}:"
    fix = finding.get("properties", {}).get("fix")
    shown = f"{finding['ruleId']}:{place} {_short(finding['message']['text'])}"
    return msg("finding_fix", shown, fix) if fix else shown


def _short(text: str) -> str:
    line = " ".join(text.split())
    # Итог вывода команды - в его конце.
    return line if len(line) <= _HEAD + _TAIL else f"{line[:_HEAD]}...{line[-_TAIL:]}"
