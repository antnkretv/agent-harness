"""One line forms of findings and values."""

import json
from typing import Any

from ..api.types import Finding, GateResult
from ..config import current
from ..journal.mask import mask_json

_WIDTH = 300


def hide(value: Any) -> Any:
    """Masks secret values in what a command prints."""
    return mask_json(value, current.load().secret_values())


def _short(text: str) -> str:
    line = " ".join(text.split())
    return line if len(line) <= _WIDTH else line[:_WIDTH] + "..."


def finding_line(finding: Finding) -> str:
    """Returns a finding as one line: check, place, message and fix command."""
    place = ""
    for location in finding.get("locations", [])[:1]:
        physical = location["physicalLocation"]
        line = physical.get("region", {}).get("startLine")
        place = f" {physical['artifactLocation']['uri']}{f':{line}' if line else ''}:"
    fix = finding.get("properties", {}).get("fix")
    return f"{finding['ruleId']}:{place} {_short(finding['message']['text'])}" + (f". Fix: {fix}" if fix else "")


def result_lines(result: GateResult) -> list[str]:
    """Returns lines of a gate result; nothing for a passed gate."""
    if result["status"] == "error":
        return [f"{result['gate']}: error: {_short(result['cause'])}"]
    return [finding_line(finding) for finding in result["findings"]] if result["status"] == "failure" else []


def value_text(value: Any) -> str:
    """Returns a config value on one line."""
    if isinstance(value, str) and value and value == value.strip() and "\n" not in value:
        return value
    return json.dumps(value, ensure_ascii=False)
