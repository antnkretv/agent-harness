"""Parsing of gate output into findings."""

import json
import os
import re
import xml.etree.ElementTree as ET
from collections.abc import Iterator
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlsplit

from ..api.gates import NOT_STARTED
from ..api.types import Finding, GateFormat, GateResult, Location, Region
from ..lib.process import TAIL
from ..messages import msg
from ..registry.typecheck import problem


def parse(gate: str, format: GateFormat, output: str, exit_code: int, pattern: str | None, *,
          root: Path, directory: Path) -> GateResult:
    """Turns the output and the exit code of a command run in the directory into a gate result with paths from the root."""
    if exit_code in NOT_STARTED:
        return {"gate": gate, "status": "error", "cause": msg("tool_not_started", output.strip()[-TAIL:])}
    findings: list[Finding] = []
    try:
        if format == "lines":
            findings = list(_lines(gate, output))
        elif format == "pattern":
            findings = list(_pattern(gate, output, pattern or ""))
        elif format == "sarif":
            findings = list(_sarif(gate, output))
        elif format == "junit":
            findings = list(_junit(gate, output))
        wrong = problem(findings, list[Finding])
        if wrong:
            raise ValueError(wrong)
    except (ValueError, KeyError, TypeError, AttributeError, ET.ParseError, re.error) as error:
        cause = msg("report_unreadable", exit_code, format, error)
        return {"gate": gate, "status": "error", "cause": cause}
    # Отчет из одних советов сбоя команды не объясняет: она могла упасть на полпути.
    if exit_code and all(is_advice(finding) for finding in findings):
        tail = output.strip()[-TAIL:]
        text = msg("gate_exit_code", exit_code, tail) if tail else msg("gate_exit_code_silent", exit_code)
        findings.append(_finding(gate, text))
    for finding in findings:
        _relate(finding, root, directory)
    if findings:
        return {"gate": gate, "status": "failure", "findings": findings}
    return {"gate": gate, "status": "success"}


def is_advice(finding: Finding) -> bool:
    """Tells whether a finding changes no exit code."""
    return finding.get("level") in ("note", "none")


def _lines(gate: str, output: str) -> Iterator[Finding]:
    yield from (_finding(gate, line.strip()) for line in output.splitlines() if line.strip())


def _pattern(gate: str, output: str, pattern: str) -> Iterator[Finding]:
    for match in re.finditer(pattern, output, re.MULTILINE):
        groups = match.groupdict()
        line = groups.get("line")
        text = (groups.get("message") or match[0]).strip()
        yield _finding(gate, text, groups.get("file"), int(line) if line else None)


def _sarif(gate: str, output: str) -> Iterator[Finding]:
    # stderr инструмента идет в тот же вывод, отчет - от первой фигурной скобки до последней.
    if "{" not in output:
        raise ValueError(msg("report_empty"))
    report = json.loads(output[output.index("{"):output.rindex("}") + 1])
    for result in (result for run in report["runs"] for result in run.get("results") or []):
        if result.get("suppressions") or result.get("baselineState") == "absent":
            continue
        finding = _finding(result.get("ruleId", gate), result["message"].get("text", ""))
        if "level" in result:
            finding["level"] = result["level"]
        places = [place["physicalLocation"] for place in result.get("locations", []) if "physicalLocation" in place]
        locations = [_location(place["artifactLocation"]["uri"], _region(place.get("region", {})))
                     for place in places if "uri" in place.get("artifactLocation", {})]
        if locations:
            finding["locations"] = locations
        properties = result.get("properties", {})
        # Раздел свободный: чужой инструмент держит под этим именем свое.
        if isinstance(properties.get("fix"), str):
            finding["properties"] = {"fix": properties["fix"]}
        yield finding


def _junit(gate: str, output: str) -> Iterator[Finding]:
    # Разбор XML без внешних сущностей: DTD в отчете JUnit не бывает, а вложенные сущности раздувают память.
    if "<!DOCTYPE" in output or "<!ENTITY" in output:
        raise ValueError(msg("report_dtd"))
    if "<" not in output:
        raise ValueError(msg("report_empty"))
    root = ET.fromstring(output[output.index("<"):output.rindex(">") + 1])
    if root.tag not in ("testsuites", "testsuite"):
        raise ValueError(msg("report_root", root.tag))
    for case in root.iter("testcase"):
        for failure in (*case.findall("failure"), *case.findall("error")):
            name = ".".join(filter(None, (case.get("classname"), case.get("name"))))
            text = failure.get("message") or (failure.text or "").strip().partition("\n")[0]
            line = case.get("line") or ""
            yield _finding(gate, f"{name}: {text}" if text else name, case.get("file"),
                           int(line) if line.isdigit() else None)


def _finding(gate: str, text: str, uri: str | None = None, line: int | None = None) -> Finding:
    finding: Finding = {"ruleId": gate, "message": {"text": text}}
    if uri:
        finding["locations"] = [_location(uri, {"startLine": line} if line else {})]
    return finding


def _relate(finding: Finding, root: Path, directory: Path) -> None:
    """Turns paths of a finding from the directory of the command to the root."""
    for location in finding.get("locations", []):
        file = location["physicalLocation"]["artifactLocation"]
        if "://" not in file["uri"]:
            path = Path(os.path.normpath(directory / file["uri"]))
            file["uri"] = (path.relative_to(root) if path.is_relative_to(root) else path).as_posix()


def _location(uri: str, region: Region) -> Location:
    if uri.startswith("file:"):
        uri = Path(unquote(urlsplit(uri).path)).as_posix()
    location: Location = {"physicalLocation": {"artifactLocation": {"uri": uri}}}
    if region:
        location["physicalLocation"]["region"] = region
    return location


def _region(source: dict[str, Any]) -> Region:
    region: Region = {}
    for key in ("startLine", "startColumn", "endLine"):
        if key in source:
            region[key] = source[key]
    return region
