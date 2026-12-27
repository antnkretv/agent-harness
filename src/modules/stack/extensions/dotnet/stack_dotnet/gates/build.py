"""Gate stack.dotnet/build: the build passes without a single diagnostic."""

import json
import os
import re
import tempfile
from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlsplit

from core.api import Finding, GateResult, process
from core.api.gates import NOT_STARTED
from core.api.types import ApiError, GateInput

from ..messages import msg, tail
from ..repo.files import apps, listed, root, text
from .result import finding, result

_PROPERTY = "CustomAfterMicrosoftCommonTargets"
_TAKEN = re.compile(rf"<{_PROPERTY}\b|[-/]p(?:roperty)?:{_PROPERTY}\s*=", re.IGNORECASE)
_TARGETS = Path(__file__).with_name("diagnostics.targets")
# Так компилятор подписывает подавление кодом анализатора, а не человеком.
_BY_ANALYZER = re.compile(r"DiagnosticSuppressor \{ Suppression Id: [A-Z]+\d+, Suppression Justification: [^\r\n{}]* \}")


def gate(input: GateInput) -> GateResult:
    name = input["gate"]
    taken = [finding(name, msg("dotnet_property_taken", _PROPERTY), path)
             for path in listed("**/*.{props,targets,csproj,fsproj,vbproj,rsp}") if _TAKEN.search(text(path))]
    return result(name, taken or [found for app in apps() for found in _built(name, app)])


# Свойство приходит из окружения: так его получает и команда, которая зовет dotnet через свой скрипт.
def _built(name: str, app: Mapping[str, Any]) -> Iterator[Finding]:
    """Builds an app and returns its diagnostics."""
    directory = app["dir"]
    with tempfile.TemporaryDirectory() as logs:
        done = process.run(app["build"], cwd=str(root() / directory), env={
            **os.environ, _PROPERTY: str(_TARGETS), "AhDiagnostics": logs, "DOTNET_CLI_UI_LANGUAGE": "en"})
        output = tail(done["output"])
        if done["exitCode"] in NOT_STARTED:
            raise ApiError(output)
        reports = [json.loads(path.read_text(encoding="utf-8-sig")) for path in sorted(Path(logs).glob("*.sarif"))]
    if done["exitCode"]:
        yield finding(name, msg("dotnet_build_failed", directory, done["exitCode"], output), directory)
    elif not reports:
        raise ApiError(msg("dotnet_no_log", directory))
    # Файл, общий для нескольких проектов и платформ, дает ту же диагностику в каждом журнале.
    found = {json.dumps(item, sort_keys=True): item for report in reports for run in report["runs"]
             for item in map(_diagnostic, run.get("results") or []) if item}
    yield from found.values()


def _diagnostic(entry: Mapping[str, Any]) -> Finding | None:
    """Returns a diagnostic that a person has to fix."""
    place: Mapping[str, Any] = next((item["physicalLocation"] for item in entry.get("locations") or [] if "physicalLocation" in item), {})
    path = Path(unquote(urlsplit(place.get("artifactLocation", {}).get("uri", "")).path))
    top = root()
    uri = path.relative_to(top).as_posix() if path.is_relative_to(top) else path.as_posix()
    suppressions = entry.get("suppressions") or []
    if suppressions and ("obj" in path.parts or all(
            _BY_ANALYZER.fullmatch(item.get("properties", {}).get("suppressionType", "")) for item in suppressions)):
        return None
    found = finding(entry.get("ruleId", "?"), entry["message"].get("text", ""), uri, place.get("region", {}).get("startLine", 0))
    found["level"] = "error" if entry.get("level") == "error" else "warning"   # note - совет, а сборка проходит без диагностик любого уровня
    return found
