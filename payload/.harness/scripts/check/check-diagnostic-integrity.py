#!/usr/bin/env python3
"""Проверяет отключение диагностики и показывает изменения исполняемой политики."""

from __future__ import annotations

import argparse
from collections import Counter
import functools
import json
from pathlib import Path
import re
import subprocess
import sys
import xml.etree.ElementTree as ET
import os

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import script_paths  # noqa: E402,F401
import ci_common  # noqa: E402
from ci_common import BASE_BRANCH, HARNESS_BLOCK, KIT_ROLES, ROOT, app_prefix, forge, get_records, msg, payload, run_strict, tracked  # noqa: E402
from generated_sources import generated  # noqa: E402
import tool_pins  # noqa: E402

SOURCE_SUFFIXES = {".ts", ".tsx", ".mts", ".cts", ".js", ".jsx", ".mjs", ".cjs", ".astro"}
RULE = re.compile(r'''["']([@\w/-]+)["']\s*:\s*(?:\[\s*)?["']?(off|warn|error|0|1|2)["']?(?=[\s,\]])''')
AUTHORED = "HarnessAuthoredCompileFiles"


def source_groups(sources: list[str]) -> dict[str, list[str]]:
    roots = sorted((app_prefix(str(app["path"])) for app in get_records("apps", [], file="project/manifest.json")
                    if app.get("stack") == "node"), key=len, reverse=True)
    groups: dict[str, list[str]] = {}
    for path in sources:
        root = next((prefix for prefix in roots if path.startswith(prefix)), None)
        if root is not None:
            groups.setdefault(root.rstrip("/") or ".", []).append(path)
    return groups


def first_install(base: str) -> bool:
    return not (show(base, ci_common.LOCK).strip() or show(base, ci_common.MOVED_LOCK).strip())


def project_part(entry: dict, text: str, installing: bool) -> str:
    if not installing or entry.get("role") != "block":
        return text
    return HARNESS_BLOCK.sub(lambda found: "" if found.group(1) == entry.get("block", "core") else found.group(0), text)


@functools.cache
def app_configs() -> frozenset[str]:
    return frozenset(path for app in get_records("apps", [], file="project/manifest.json")
                     for path in (app.get("configs") if isinstance(app.get("configs"), list) else []) if isinstance(path, str))


def policy_file(path: str) -> bool:
    name = Path(path).name
    return path in app_configs() or name in {".editorconfig", "tsconfig.base.json"} or name.endswith(".globalconfig") or (
        name.startswith(("eslint", "tsconfig")) and name.endswith((".js", ".mjs", ".json"))) or (
        path.startswith((".config/", ".harness/kit/scripts/", ".github/workflows/", ".harness/kit/githooks/", ".harness/"))) or (
        path.endswith((".props", ".targets", ".csproj", ".ruleset", ".runsettings")))


NUGET_CODE = re.compile(r"NU\d{4}", re.IGNORECASE)


def packaging_only(value: str) -> bool:
    codes = [code.strip() for code in re.split(r"[;,]", value.replace("$(NoWarn)", "")) if code.strip()]
    return bool(codes) and all(NUGET_CODE.fullmatch(code) for code in codes)


@functools.cache
def template_folder(folder: str) -> bool:
    if folder in ("", "."):
        return False
    return Path(ROOT, folder, ".template.config", "template.json").is_file() or template_folder(os.path.dirname(folder))


def template_content(path: str) -> bool:
    return template_folder(os.path.dirname(path))


def show(base: str, path: str) -> str:
    return (ci_common.base_read(base, path) or b"").decode("utf-8", "replace")


def masked(text: str) -> str:
    return re.sub(r"""//[^\n]*|/\*.*?\*/|(["'`])(?:\\.|(?!\1).)*\1""",
                  lambda found: found.group(1) + " " * (len(found.group(0)) - 2) + found.group(1) if found.group(1)
                  else re.sub(r"[^\n]", " ", found.group(0)), text, flags=re.DOTALL)


def eslint_rules(text: str) -> list[tuple[str, str, str]]:
    skeleton, owner, opened, closing = masked(text), [], [], {}
    for index, char in enumerate(skeleton):
        owner.append(opened[-1] if opened else -1)
        if char in "{[":
            opened.append(index)
        elif char in "}]" and opened:
            closing[opened.pop()] = index
    rules = []
    for found in RULE.finditer(text):
        rule, level = found.groups()
        block = owner[owner[found.start()]] if owner[found.start()] >= 0 else -1
        scope = "" if block < 0 else ";".join(
            key.group(1) + "=" + " ".join(text[key.end() - 1:closing.get(key.end() - 1, key.end()) + 1].split())
            for key in re.finditer(r"\b(files|ignores)\s*:\s*\[", skeleton[:closing.get(block, len(text))])
            if key.start() > block and owner[key.start()] == block)
        rules.append((rule, scope, {"0": "off", "1": "warn", "2": "error"}.get(level, level)))
    return rules


def renamed(rule: str, scope: str, level: str, gone: Counter, old_ids: set[str], new_ids: set[str],
            pairs: dict[str, str]) -> bool:
    if rule in old_ids:
        return False
    suffix = rule.rsplit("/", 1)[-1]
    candidates = [old for (old, where, was), count in gone.items() if count and where == scope and was == level
                  and old not in new_ids and pairs.get(old, rule) == rule and (old in pairs or rule not in pairs.values())]
    if not candidates:
        return False
    old = min(candidates, key=lambda name: (name.rsplit("/", 1)[-1] != suffix, name))
    gone[(old, scope, level)] -= 1
    pairs[old] = rule
    return True


def severities(text: str) -> dict[tuple[str, str], str]:
    section = ""
    result = {}
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("["):
            section = line
        elif ".severity" in line and "=" in line:
            name, value = map(str.strip, line.split("=", 1))
            result[(section, name)] = value
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", default=BASE_BRANCH)
    args = parser.parse_args()
    run_strict("git", "rev-parse", "--verify", args.base, unread=msg("gate_tree_unread"))
    failures: list[tuple[str, int, str]] = []
    paths = tracked()
    untracked = [path for path in run_strict("git", "ls-files", "--others", "--exclude-standard", "-z", unread=msg("gate_tree_unread")).split("\0") if path and not payload(path)]
    paths.extend(untracked)
    diffed = {*ci_common.with_kit(run_strict("git", "diff", "--name-only", args.base, unread=msg("gate_tree_unread")).splitlines(),
                                  args.base), *untracked}
    sources = []
    files = ci_common.shell_files()
    installing = first_install(args.base)
    node = "node" in tool_pins.stacks()
    for path in sorted(set(paths)):
        file = Path(ROOT, path)
        if not file.is_file() or generated(path) or template_content(path):
            continue
        if file.name == ".editorconfig" or file.name.endswith(".globalconfig"):
            if re.search(rf"^\s*build_property\.{AUTHORED}\s*=", file.read_text(encoding="utf-8"), re.MULTILINE | re.IGNORECASE):
                failures.append((path, 1, msg("integrity_compile_inputs")))
        if file.suffix == ".cs":
            text = file.read_text(encoding="utf-8")
            if re.search(r"^\s*//\s*<auto-generated", text, re.MULTILINE) or file.name.endswith((".g.cs", ".g.i.cs", ".generated.cs", ".Designer.cs")):
                failures.append((path, 1, msg("integrity_generated")))
        if file.suffix in SOURCE_SUFFIXES and node:
            sources.append(path)
        if file.suffix in {".csproj", ".props", ".targets"}:
            xml = ET.parse(file)
            for target in xml.iter():
                if target.tag.rsplit("}", 1)[-1] == "Target" and any(
                    element.tag.rsplit("}", 1)[-1] == "Compile" or element.get("ItemName") == "Compile" for element in target.iter()
                ):
                    failures.append((path, 1, msg("integrity_late_compile")))
            owned = path in app_configs()
            for element in xml.iter():
                name = element.tag.rsplit("}", 1)[-1]
                value = (element.text or "").strip()
                if name == AUTHORED and not owned:
                    failures.append((path, 1, msg("integrity_compile_inputs")))
                if name == "NoWarn":
                    if not owned and not packaging_only(value):
                        failures.append((path, 1, msg("integrity_nowarn")))
                elif name in {"RunAnalyzers", "RunAnalyzersDuringBuild", "RunAnalyzersDuringLiveAnalysis", "EnableNETAnalyzers", "TreatWarningsAsErrors", "EnforceCodeStyleInBuild", "GenerateDocumentationFile", "EnableDefaultCompileItems"} and value.lower() == "false":
                    failures.append((path, 1, msg("integrity_disabled", name)))
                elif name == "CodeAnalysisRuleSet" and value:
                    failures.append((path, 1, msg("integrity_disabled", name)))
                elif name == "SkipCompilerExecution" and value.lower() == "true":
                    failures.append((path, 1, msg("integrity_disabled", name)))
                elif name == "WarningsNotAsErrors" and value.replace("$(WarningsNotAsErrors)", "").strip("; "):
                    failures.append((path, 1, msg("integrity_disabled", name)))

    groups = {os.path.join(ROOT, app): group for app, group in source_groups(sources).items()}
    unread: list[tuple[str, int, str]] = []
    try:
        parsed = json.loads(subprocess.run(["node", ".harness/kit/scripts/check/diagnostic-comments.mjs"], cwd=ROOT,
                                           input=json.dumps(groups), text=True, encoding="utf-8", capture_output=True,
                                           check=True).stdout) if groups else {"findings": [], "unresolved": []}
        failures += [(finding["path"], finding["line"], msg("integrity_source_directive")) for finding in parsed["findings"]]
        unread += [(os.path.relpath(app, ROOT), 1, msg("integrity_parser", os.path.relpath(app, ROOT)))
                   for app in parsed["unresolved"]]
    except (OSError, subprocess.CalledProcessError, json.JSONDecodeError) as error:
        unread.append((".", 1, msg("integrity_parser", ".")))
        if isinstance(error, subprocess.CalledProcessError):
            print(error.stderr, file=sys.stderr)

    changed = sorted(path for path in diffed
                     if not payload(path) and not (Path(ROOT, path).is_file() and generated(path)))
    for path in changed:
        file = Path(ROOT, path)
        if not file.is_file() or not policy_file(path):
            continue
        entry = files.get(path, {})
        if installing and entry.get("role") in KIT_ROLES:
            continue
        current = project_part(entry, file.read_bytes().decode("utf-8", "replace").replace("\r\n", "\n").replace("\r", "\n"),
                               installing)
        if not current:
            continue
        previous = project_part(entry, show(args.base, path), installing)
        if file.name == ".editorconfig" or file.name.endswith(".globalconfig"):
            old = severities(previous)
            if current.count("generated_code = true") > previous.count("generated_code = true"):
                failures.append((path, 1, msg("integrity_generated")))
            levels = {"none": 0, "silent": 1, "suggestion": 2, "warning": 3, "error": 4}
            new = severities(current)
            gone = Counter((name, section, severity) for (section, name), severity in old.items() if (section, name) not in new)
            old_ids, new_ids, pairs = {name for _, name in old}, {name for _, name in new}, {}
            for key, severity in new.items():
                if (severity in {"none", "silent"} and old.get(key) != severity
                        and not renamed(key[1], key[0], severity, gone, old_ids, new_ids, pairs)) or (
                    key in old and levels.get(severity, 4) < levels.get(old[key], 4)
                ):
                    failures.append((path, 1, msg("integrity_severity", ":".join(key))))
        if file.name.startswith("eslint") and file.suffix in {".js", ".mjs"}:
            before, after = eslint_rules(previous), eslint_rules(current)
            gone = Counter(entry for entry in before if entry[2] == "off") - Counter(entry for entry in after if entry[2] == "off")
            old_ids, new_ids, pairs = {rule for rule, _, _ in before}, {rule for rule, _, _ in after}, {}
            old_off = Counter(rule for rule, _, level in before if level == "off")
            for rule, scope, level in after:
                if level != "off":
                    continue
                if old_off[rule]:
                    old_off[rule] -= 1
                elif not renamed(rule, scope, level, gone, old_ids, new_ids, pairs):
                    failures.append((path, 1, msg("integrity_severity", rule)))
            old_rules = Counter((rule, level) for rule, _, level in before)
            new_rules = Counter((rule, level) for rule, _, level in after)
            for rule, level in new_rules - old_rules:
                if level == "warn" and old_rules[(rule, "error")] > new_rules[(rule, "error")]:
                    failures.append((path, 1, msg("integrity_severity", rule)))

    policy = [path for path in changed if policy_file(path)]
    report = [msg("integrity_policy_header"), *(f"- `{path}`" for path in policy)] if policy else []
    if report:
        print("\n".join(report))
        forge.step_summary("\n".join(report) + "\n")
    for path, line, reason in failures + unread:
        print(f"{path}:{line}: {reason}")
    print(msg("integrity_failed", len(failures)) if failures else msg("integrity_unread", len(unread)) if unread
          else msg("integrity_clean", len(paths)))
    return 1 if failures else 2 if unread else 0


if __name__ == "__main__":
    raise SystemExit(main())
