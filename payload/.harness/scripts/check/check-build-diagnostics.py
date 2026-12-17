#!/usr/bin/env python3
from __future__ import annotations

import argparse
import glob
import json
import os
import re
import shlex
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlparse
from urllib.request import url2pathname

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import script_paths  # noqa: E402,F401
from ci_common import ROOT, UNCHECKED, annotation, bash, get_records, harness_file, ignored, tracked  # noqa: E402
from manifest import app_entries  # noqa: E402
from tool_pins import solution_projects  # noqa: E402

LOG_NAME = "diagnostics.sarif"
BUILD_WARNING = re.compile(r"^(?P<path>.*?)\(\d+,\d+\): warning (?!NU|MSB|NETSDK)[A-Za-z]+\d+: .*?(?= \[[^\]]+\]$|$)",
                           re.MULTILINE)
TARGETS = "dotnet/Harness.Build.targets"
PROPERTY = "CustomAfterMicrosoftCommonTargets"
ASSIGNED = re.compile(rf"<{PROPERTY}\b|[-/]p(?:roperty)?:{PROPERTY}\s*=", re.I)
MSBUILD_FILES = (".props", ".targets", ".csproj", ".rsp")
CONFIGURATION = re.compile(r"(?:^|\s)(?:-c|--configuration)[\s=]+([\w.-]+)")
SEMANTIC = re.compile(r"DiagnosticSuppressor \{ Suppression Id: [A-Z]+\d+, Suppression Justification: [^\r\n{}]* \}")
SOURCE_FILES = frozenset(tracked())


def skipped(path: str) -> bool:
    relative = (os.path.relpath(path, ROOT) if os.path.isabs(path) else path).replace(os.sep, "/")
    if relative in SOURCE_FILES:
        return ignored(relative)
    return not relative.startswith("../") and "/obj/" in relative


def semantic_suppression(result: dict) -> bool:
    suppressions = result.get("suppressions", [])
    if not suppressions:
        return False
    return all(SEMANTIC.fullmatch(suppression.get("properties", {}).get("suppressionType", "")) for suppression in suppressions)


def logs(configuration: str, solution: str) -> list[str]:
    solution_root = os.path.abspath(os.path.join(ROOT, os.path.dirname(solution)))
    directories = {
        os.path.dirname(os.path.join(ROOT, path))
        for path in SOURCE_FILES
        if path.endswith(".csproj") and os.path.isfile(os.path.join(ROOT, path))
        and os.path.commonpath((solution_root, os.path.abspath(os.path.join(ROOT, path)))) == solution_root
    }
    directories |= {str(path.parent) for path in solution_projects(Path(ROOT, solution))}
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


def diagnostics(path: str) -> list[tuple[str, int, int, str, str, str, str]]:
    with open(path, encoding="utf-8") as handle:
        log = json.load(handle)
    found = []
    for run in log.get("runs", []):
        about = rule_texts(run)
        for result in run.get("results", []):
            source = location(result)
            if result.get("suppressions") and (skipped(source[0]) or semantic_suppression(result)):
                continue
            text = result.get("message", {}).get("text", "")
            rule = result.get("ruleId", "?")
            found.append((*source, result.get("level", "warning"), rule, text, about.get(rule, "")))
    return found


def own_targets(solution: str, command: str) -> list[str]:
    home = os.path.dirname(os.path.join(ROOT, solution))
    files = []
    for path in SOURCE_FILES:
        folder = os.path.dirname(os.path.join(ROOT, path))
        if path.endswith(MSBUILD_FILES) and os.path.commonpath((home, folder)) in (home, folder) \
                and os.path.isfile(os.path.join(ROOT, path)) and ASSIGNED.search(Path(ROOT, path).read_text(encoding="utf-8", errors="replace")):
            files.append(path)
    return files + [command] * bool(ASSIGNED.search(command)) + ["$" + PROPERTY] * (PROPERTY in os.environ)


def output_build(entry: dict) -> int:
    built = subprocess.run([bash(), "-c", entry["command"] + " -t:Rebuild"], cwd=os.path.join(ROOT, entry["cwd"]), check=False,
                           env={**os.environ, "DOTNET_CLI_UI_LANGUAGE": "en"},
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace")
    print(built.stdout, end="")
    found = sorted({found.group(0).strip() for found in BUILD_WARNING.finditer(built.stdout)
                    if not skipped(found.group("path").strip())})
    for line in found:
        print(line)
    if found:
        print(annotation("error", "diag_found", len(found)))
        return 1
    return built.returncode


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--app", required=True)
    parser.add_argument("--output", action="store_true")
    args = parser.parse_args()

    app = next((app for app in get_records("apps", []) if app.get("id") == args.app and app.get("stack") == "dotnet"), {})
    entry = next((entry for entry in app_entries(app).values() if entry.get("gate") == "build-diagnostics"), None) if app else None
    chosen = CONFIGURATION.search(entry["command"]) if entry else None
    configuration = chosen[1] if chosen else "Debug"
    if not entry or not entry["command"]:
        print(annotation("error", "diag_no_logs", LOG_NAME, configuration))
        return UNCHECKED
    if args.output:
        return output_build(entry)
    if clash := own_targets(app["solution"], entry["command"]):
        print(annotation("error", "diag_custom_targets", ", ".join(clash), PROPERTY))
        return 1
    built = subprocess.run([bash(), "-c", f"{entry['command']} -p:{PROPERTY}={shlex.quote(harness_file(TARGETS))}"],
                           cwd=os.path.join(ROOT, entry["cwd"]), check=False)
    if built.returncode:
        return built.returncode
    paths = logs(configuration, app["solution"])
    if not paths:
        print(annotation("error", "diag_no_logs", LOG_NAME, configuration))
        return UNCHECKED

    found = sorted({item for path in paths for item in diagnostics(path)})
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
