#!/usr/bin/env python3
from __future__ import annotations

import argparse
import glob
import json
import os
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from urllib.parse import urlparse
from urllib.request import url2pathname

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import script_paths  # noqa: E402,F401
from ci_common import ROOT, UNCHECKED, annotation, msg, tracked  # noqa: E402
from generated_sources import generated as owned_generated  # noqa: E402
from tool_pins import solution_projects  # noqa: E402

LOG_NAME = "diagnostics.sarif"
SEMANTIC = re.compile(r"DiagnosticSuppressor \{ Suppression Id: [A-Z]+\d+, Suppression Justification: [^\r\n{}]* \}")
SOURCE_FILES = frozenset(tracked())


def generated(path: str) -> bool:
    relative = (os.path.relpath(path, ROOT) if os.path.isabs(path) else path).replace(os.sep, "/")
    if relative in SOURCE_FILES:
        return owned_generated(relative)
    return not relative.startswith("../") and "/obj/" in relative


def semantic_suppression(result: dict) -> bool:
    suppressions = result.get("suppressions", [])
    if not suppressions:
        return False
    return all(SEMANTIC.fullmatch(suppression.get("properties", {}).get("suppressionType", "")) for suppression in suppressions)


def project_graph(project: str) -> set[str]:
    seen: set[str] = set()
    pending = [os.path.abspath(project)]
    while pending:
        current = pending.pop()
        if current in seen:
            continue
        seen.add(current)
        for reference in ET.parse(current).getroot().findall(".//{*}ProjectReference"):
            include = reference.get("Include", "").replace("\\", "/")
            pending.append(os.path.normpath(os.path.join(os.path.dirname(current), include)))
    return {os.path.dirname(path) for path in seen}


def logs(configuration: str, solution: str, folder: str, project: str | None) -> list[str]:
    if project is None:
        solution_root = os.path.abspath(os.path.join(ROOT, folder))
        directories = {
            os.path.dirname(os.path.join(ROOT, path))
            for path in SOURCE_FILES
            if path.endswith(".csproj") and os.path.isfile(os.path.join(ROOT, path))
            and os.path.commonpath((solution_root, os.path.abspath(os.path.join(ROOT, path)))) == solution_root
        }
        directories |= {str(path.parent) for path in solution_projects(Path(ROOT, solution))}
    else:
        directories = project_graph(project)
    return [
        path
        for directory in directories
        for path in glob.glob(os.path.join(directory, "obj", configuration, "**", LOG_NAME), recursive=True)
    ]


def location(result: dict) -> tuple[str, int, int]:
    physical = (result.get("locations") or [{}])[0].get("physicalLocation", {})
    uri = physical.get("artifactLocation", {}).get("uri", "")
    region = physical.get("region", {})
    path = url2pathname(urlparse(uri).path)
    try:
        path = os.path.relpath(path, ROOT)
    except ValueError:
        pass
    return path.replace(os.sep, "/"), region.get("startLine", 0), region.get("startColumn", 0)


def rule_texts(run: dict) -> dict[str, str]:
    rules = run.get("tool", {}).get("driver", {}).get("rules", [])
    return {rule["id"]: (rule.get("fullDescription") or {}).get("text") or rule.get("helpUri", "") for rule in rules}


def diagnostics(path: str, folder: str) -> list[tuple[str, int, int, str, str, str, str]]:
    with open(path, encoding="utf-8") as handle:
        log = json.load(handle)
    found = []
    for run in log.get("runs", []):
        about = rule_texts(run)
        for result in run.get("results", []):
            source = location(result)
            if result.get("suppressions") and (generated(source[0]) or semantic_suppression(result)):
                continue
            text = result.get("message", {}).get("text", "")
            rule = result.get("ruleId", "?")
            found.append((*source, result.get("level", "warning"), rule, text, about.get(rule, "")))
    return found


def main() -> int:
    parser = argparse.ArgumentParser(description=msg("diagnostics_cli"))
    parser.add_argument("--configuration", required=True, help=msg("diagnostics_cli_configuration"))
    parser.add_argument("--solution", required=True, help=msg("diagnostics_cli_solution"))
    parser.add_argument("--project", help=msg("diagnostics_cli_project"))
    args = parser.parse_args()

    folder = os.path.dirname(args.solution) or "."
    paths = logs(args.configuration, args.solution, folder, args.project)
    if not paths:
        print(annotation("error", "diag_no_logs", LOG_NAME, args.configuration))
        return UNCHECKED

    found = sorted({item for path in paths for item in diagnostics(path, folder)})
    for file, line, column, level, rule, text, about in found:
        print(f"{file}({line},{column}): {level} {rule}: {text}")
        if about:
            print(f"    {about}")

    if found:
        print(annotation("error", "diag_found", len(found)))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
