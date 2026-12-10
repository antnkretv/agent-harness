from __future__ import annotations

import argparse
from collections import Counter
import functools
import importlib.util
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

from .catalog import effective, enabled, load_catalog, load_kit, load_methodology, lookup, manifest_defaults, setting_or_default, validate, wanted
from .documents import ENTRY_LINES, block_text, markers, outside_text, unwired
from .render import absent_paths, plan
from .resources import (
    document_seed,
    HERE,
    INSTALLER,
    LOCK,
    LINE,
    METHODOLOGY,
    PROJECT,
    Refusal,
    git,
    hidden,
    ignored_lines,
    index_modes,
    kit_tree,
    layer_manifest,
    load_json,
    manifest_moved,
    msg,
    GITHOOKS,
    kit_path,
    link_of,
    visible_path,
    read_lock,
    repository,
    say,
    tracks_modes,
)
from .state import Installer, version_tuple
from .links import installed_links, installed_test


SHELL_BUILTINS = frozenset({"cd", "test", "[", "exit", "true", ":", "export", "set", "source", ".", "eval", "exec", "command"})


@dataclass
class Finding:
    level: str
    text: str


def integrity(root: Path, lock: dict) -> list[Finding]:
    files = lock["files"]
    managed = [path for path, entry in files.items()
               if entry.get("role") != "seed" or (root / path).is_file() and not document_seed(path, entry)]
    try:
        lines = ignored_lines(root, managed)
        lines += [msg("verify_hidden", path, pattern, source, number) for path, pattern, source, number in hidden(root, files)]
    except Refusal as refusal:
        lines = [str(refusal)]
    return [Finding("error", line) for line in lines]


def outside_blocks(root: Path, lock: dict) -> list[Finding]:
    found = []
    for path, entry in sorted(lock["files"].items()):
        target = root / path
        if entry.get("role") == "block" and target.is_file() and outside_text(
                path, target.read_text(encoding="utf-8", errors="replace"), entry.get("block", "core")):
            found.append(Finding("error", msg("verify_outside_blocks", path, INSTALLER)))
    return found


def modes(root: Path, lock: dict, kit: dict) -> list[Finding]:
    if tracks_modes(root):
        return []
    index, files = index_modes(root), kit.get("files", {})
    return [Finding("error", msg("verify_mode", path)) for path in sorted(lock["files"])
            if files.get(path, {}).get("executable") and index.get(path) == "100644"]


def twice(rules: list[dict]) -> list[str]:
    counts = Counter(rule.get("id") for rule in rules)
    return sorted((name for name, count in counts.items() if count > 1), key=str)


def rule_registry(methodology: dict, project: dict, catalog: dict) -> list[dict]:
    return shipped_module("lib/manifest.py").rule_records(methodology, project, catalog)


def registry(root: Path, methodology: dict, project: dict, rules: list[dict]) -> list[Finding]:
    known = {rule["id"] for rule in methodology.get("rules", [])}
    given = project.get("rules") if isinstance(project.get("rules"), dict) else {}
    found = [Finding("error", msg("verify_disabled_unknown", name)) for name, entry in given.items()
             if isinstance(entry, dict) and entry.get("enabled") is False and name not in known]
    found += [Finding("error", msg("verify_module_twice", name)) for name in twice(rules)]
    for rule in rules:
        command = rule.get("command")
        if command is not None and not (isinstance(command, list) and command and all(isinstance(a, str) for a in command)
                                        and rule.get("gate") in command):
            found.append(Finding("error", msg("verify_command_invalid", rule.get("id"))))
        gate = rule.get("gate")
        if "off" not in rule and gate and not (root / gate).exists():
            found.append(Finding("error", msg("verify_gate_missing", rule.get("id"), gate)))
    found += [Finding("error", msg("verify_module_missing", rule["id"])) for rule in load_methodology()["rules"] if rule["id"] not in known]
    return found


def located(tool: str) -> str | None:
    executables = shipped_module("lib/executables.py")
    path = executables.tool_path()
    return shutil.which(executables.bash(path=path) if tool == "bash" else tool, path=path)


def shipped(relative: str) -> str:
    kit = HERE / "payload/.harness" / relative
    return str(kit if kit.exists() else HERE.parent / relative)


def expanded(command: list[str]) -> list[str]:
    return [shipped(part[len("{platform}/"):]) if part.startswith("{platform}/") else part for part in command]


def found_version(probe: list[str]) -> str | None:
    probe = expanded(probe)
    path = located(probe[0])
    if path is None:
        return None
    done = subprocess.run([path, *probe[1:]], capture_output=True, text=True, encoding="utf-8", errors="replace")
    match = re.search(r"\d+(?:\.\d+)+", done.stdout + done.stderr)
    return match.group(0) if match else None if done.returncode else "?"


QUIET = {"GIT_TERMINAL_PROMPT": "0", "GCM_INTERACTIVE": "never"}
STATUS_SECONDS = 30


TOKENS, TOKEN_UNSET, TOKEN_UNCHECKED = ".harness/kit/lib/tokens.py", 2, 3


def token_name(project: dict, token: str) -> str:
    if "/" not in token:
        return token
    path, _, key = token.rpartition(".")
    value = setting_or_default(project, path, key)
    return str(value.get("secret") or "") if isinstance(value, dict) else ""


def token_needs(kit: dict, project: dict) -> list[tuple[str, bool]]:
    paths = enabled(project)
    return [(token_name(project, item["token"]), item["need"] == "required") for item in kit.get("dependencies", [])
            if "token" in item and wanted(item, paths)]


def token_state(root: Path, name: str, script: Path | None = None, value: str | None = None) -> tuple[int, str]:
    script = script or root / TOKENS
    if not script.is_file():
        return TOKEN_UNSET, msg("token_no_layer", TOKENS)
    command, given = [sys.executable, str(script), name], None
    if value is not None:
        command, given = [sys.executable, str(script), "--stdin", name], value + "\n"
    try:
        done = run_gate(root, command, timeout=STATUS_SECONDS, input=given)
    except subprocess.TimeoutExpired:
        return TOKEN_UNCHECKED, msg("doctor_timeout", STATUS_SECONDS)
    return done.returncode, (done.stdout.strip() or done.stderr.strip()).removeprefix(f"{name}: ")


def status_of(command: list[str], root: Path) -> tuple[bool, str]:
    path = located(command[0])
    if path is None:
        return False, msg("doctor_absent", command[0])
    env = {**os.environ, **QUIET}
    if not (env.get("GIT_SSH_COMMAND") or env.get("GIT_SSH")
            or git(root, "config", "--get", "core.sshCommand", check=False)):
        env["GIT_SSH_COMMAND"] = "ssh -o BatchMode=yes"
    try:
        done = run_gate(root, [path, *command[1:]], env=env, timeout=STATUS_SECONDS)
    except subprocess.TimeoutExpired:
        return False, msg("doctor_timeout", STATUS_SECONDS)
    return done.returncode == 0, "" if done.returncode == 0 else (done.stderr or done.stdout).strip() or str(done.returncode)


@dataclass
class Requirement:
    name: str
    need: str
    expected: str
    found: str
    level: str
    purpose: str = ""
    detail: str = ""
    source: str = ""


def purpose_key(name: str) -> str:
    return "dep_" + re.sub(r"[^a-z0-9]+", "_", name.lower())


def requirements(kit: dict, project: dict, ci: bool, root: Path | None = None, local: bool = True) -> list[Requirement]:
    rows = []
    paths = enabled(project)
    for item in kit.get("dependencies", []):
        if item.get("pinSetting"):
            item = {**item, "pinned": lookup(project, item["pinSetting"])}
        need = item["need"]
        expected = item.get("minimum") and ">= " + item["minimum"] or item.get("pinned") or item.get("verified") or "-"
        if not wanted(item, paths) or item.get("local") and (ci or not local):
            continue
        if item.get("reviewer") and (lookup(project, "modules.agents.settings.review") != "local"
                                     or lookup(project, "modules.agents.settings.reviewer") != item["reviewer"]):
            continue
        hard = need == "required" or (need == "ci" and ci)
        miss = "error" if hard else ("warning" if need == "ci" or item.get("reviewer") else "info")
        purpose = msg(purpose_key(item["name"]))
        if "token" in item:
            name = token_name(project, item["token"])
            code, detail = token_state(root or Path.cwd(), name)
            level = "ok" if code == 0 else "warning" if code == TOKEN_UNCHECKED or need == "optional" else miss
            rows.append(Requirement(name, need, "-", msg("token_missing") if code == TOKEN_UNSET else msg("token_set"),
                                    level, purpose, detail))
            continue
        if "env" in item:
            names = [name for name in item["env"] if os.environ.get(name)]
            rows.append(Requirement(item["name"], need, " | ".join(item["env"]), names[0] if names else "-",
                                    "ok" if names else miss, purpose))
            continue
        if "status" in item:
            ok, detail = status_of(item["status"], root or Path.cwd())
            rows.append(Requirement(item["name"], need, "-", "ok" if ok else "-", "ok" if ok else miss,
                                    purpose, detail))
            continue
        if "probe" not in item:
            rows.append(Requirement(item["name"], need, expected, item.get("source", "-"), "info", purpose))
            continue
        version = found_version(item["probe"])
        if version is None:
            level = miss
        elif item.get("minimum") and version != "?" and version_tuple(version) < version_tuple(item["minimum"]):
            level = "error" if hard else "warning"
        elif item.get("pinned") and version != "?" and version_tuple(version) < version_tuple(item["pinned"]):
            level = "warning"
        else:
            level = "ok"
        rows.append(Requirement(item["name"], need, expected, version or "-", level, purpose,
                                source=item.get("source", "")))
    return rows


def tools(kit: dict, project: dict) -> list[Finding]:
    found = []
    for row in requirements(kit, project, False, local=False):
        if row.level in ("error", "warning"):
            text = msg("verify_tool_version", row.name, row.expected, row.found) if row.found != "-" else \
                msg("verify_tool_source", row.name, row.source) if row.expected == "-" and row.source else \
                msg("verify_tool", row.name, row.expected)
            found.append(Finding(row.level, text))
    return found


def doctor(args: argparse.Namespace) -> int:
    root = repository(args.target)
    kit = load_kit(HERE)
    project_path = root / PROJECT
    project = effective(load_json(project_path, msg("no_project", project_path))) if project_path.exists() else {}
    rows = requirements(kit, project, args.ci, root)
    width = max(len(row.name) for row in rows)
    for row in rows:
        print(f"  {row.level:<8} {row.name:<{width}}  {row.need:<13} {row.expected:<12} {row.found:<10} {row.purpose}")
        for line in row.detail.splitlines() if row.level != "ok" else []:
            print(f"           {line}")
    errors = sum(row.level == "error" for row in rows)
    say("doctor_summary", errors, sum(row.level == "warning" for row in rows))
    return 1 if errors else 0


def app_entries(root: Path, project: dict) -> list[Finding]:
    layer = layer_manifest()
    found = []
    for app in project.get("apps", []) if isinstance(project.get("apps"), list) else []:
        if not isinstance(app, dict):
            continue
        for role, entry in layer["app_entries"](app).items():
            if not entry["command"]:
                continue
            try:
                words = shlex.split(entry["command"])
            except ValueError:
                words = []
            program = next((word for word in words if not re.fullmatch(r"\w+=.*", word)), "")
            if program in SHELL_BUILTINS:
                continue
            if not (located(program) or (root / entry["cwd"] / program).is_file()):
                found.append(Finding("error", msg("verify_entry_program", app.get("id"), role, program)))
        if unset := layer["unset_roles"](app):
            found.append(Finding("error", msg("verify_entries_unset", app.get("id"), ", ".join(unset))))
    return found


def stack_files(root: Path, project: dict) -> list[Finding]:
    folders = dict.fromkeys(str(app.get("path") or ".") for app in manifest_defaults().dotnet_apps(project))
    return [finding for folder in folders for finding in app_pin(root, folder)]


def app_pin(root: Path, folder: str) -> list[Finding]:
    found = shipped_module("lib/dotnet_sdk.py").pin_folder((root / folder).resolve(), root.resolve())
    where = found.path.relative_to(root.resolve()).as_posix()
    if found.problem == "missing":
        return [Finding("error", msg("verify_global_json", folder, where))]
    if found.problem == "unreadable":
        return [Finding("error", msg("verify_global_json_unreadable", where))]
    if found.problem:
        return [Finding("error", msg("verify_global_json_version", where, found.version or "-"))]
    return []


def disabled_gates(rules: list[dict]) -> dict[str, str]:
    return {rule["gate"]: rule["id"] for rule in rules if rule.get("gate") and "off" in rule}


def gate_off(title: str, script: str, off: dict[str, str], found: list[Finding]) -> bool:
    if script in off:
        found.append(Finding("warning", msg("verify_gate_off", title, off[script])))
    return script in off


@functools.cache
def shipped_module(relative: str):
    spec = importlib.util.spec_from_file_location("harness_" + Path(relative).stem, shipped(relative))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def executable_resolver():
    return shipped_module("lib/executables.py").executable


def run_gate(root: Path, command: list[str], **extra) -> subprocess.CompletedProcess:
    if os.name == "nt":
        program = command[0]
        command = [executable_resolver()(program, path=extra.get("env", os.environ).get("PATH")), *command[1:]]
    return subprocess.run(command, cwd=root, capture_output=True, text=True, encoding="utf-8", errors="replace", **extra)


def gates(root: Path, off: dict[str, str], absent: frozenset[str]) -> list[Finding]:
    found = []
    python = sys.executable
    scripts = ".harness/kit/scripts/check/"
    checks = [
        [python, scripts + "check-pipeline.py"],
        [python, scripts + "check-agent-files.py"],
        [python, scripts + "check-docs.py", "--area", "docs", "--anchors"],
        [python, scripts + "check-text-registry.py"],
        [python, scripts + "check-comments.py", "--all"],
        [python, scripts + "check-adr-refs.py"],
        [python, scripts + "check-area-profiles.py"],
        [python, scripts + "check-review-label.py"],
    ]
    for command in checks:
        title = " ".join([os.path.basename(command[1]), *command[2:]])
        if command[1] in absent or gate_off(title, command[1], off, found):
            continue
        if not (root / command[1]).exists():
            found.append(Finding("error", msg("verify_gate_absent", title)))
            continue
        done = run_gate(root, command)
        if done.returncode != 0:
            tail = "\n".join((done.stdout + done.stderr).strip().splitlines()[-15:])
            found.append(Finding("error", msg("verify_gate_failed", title, done.returncode) + "\n" + tail))
    return found


PROBE_WORDS = 1000


def probes(root: Path, project: dict, off: dict[str, str], absent: frozenset[str]) -> list[Finding]:
    found = []
    python = sys.executable
    scripts = root / ".harness/kit/scripts"
    registries = [scripts / "messages.env", *sorted(scripts.glob("*/messages.env")), root / ".harness/kit/messages.env",
                  root / ".harness/project/messages.env"]
    templates = {key: value for path in registries if path.is_file() for key, value in LINE.findall(path.read_text(encoding="utf-8"))}
    with tempfile.TemporaryDirectory(dir=root) as folder:
        work = Path(folder)
        bad_commit = work / "COMMIT_EDITMSG"
        bad_commit.write_text("bad header without type\n", encoding="utf-8", newline="\n")
        bad_comment = work / "probe.sh"
        bad_comment.write_text("#!/usr/bin/env bash\n" + msg("probe_history_comment") + "\necho ok\n", encoding="utf-8", newline="\n")
        bad_adr = work / "probe.md"
        bad_adr.write_text(msg("probe_adr_text", "ADR-%04d" % 91) + "\n", encoding="utf-8", newline="\n")
        bad_registry = work / "messages.env"
        bad_registry.write_text("MSG_probe='" + msg("probe_prose_text", "\u2014") + "'\n", encoding="utf-8", newline="\n")
        tool = run_gate(root, [python, ".harness/kit/lib/forge.py", "comment-tool"], check=True).stdout.strip()
        text = " ".join([msg("probe_volume_word")] * PROBE_WORDS)
        overflow = json.dumps({"tool_name": tool, "tool_input": {"body": text}}, ensure_ascii=False)
        branch = "" if ".harness/kit/scripts/check/check-pr-issue-link.py" in absent else run_gate(
            root, [python, ".harness/kit/lib/tracker.py", "probe-branch"], check=True).stdout.strip()
        cases = [
            ("commit-format.sh", ["bash", ".harness/kit/scripts/check/commit-format.sh", bad_commit.relative_to(root).as_posix()], {}, None, "commit_bad_header"),
            ("check-adr-refs.py", [python, ".harness/kit/scripts/check/check-adr-refs.py", "--files", str(bad_adr)], {}, None, "adr_no_area"),
            ("check-pr-issue-link.py", [python, ".harness/kit/scripts/check/check-pr-issue-link.py"],
             {"PR_BRANCH": branch, "PR_NUMBER": "", "PR_BODY": msg("probe_pr_body")}, None, "pr_issue_missing"),
        ]
        cases.append(("check-comments.py", [python, ".harness/kit/scripts/check/check-comments.py", "--files", str(bad_comment)],
                      {}, None, "comments_failed"))
        cases.append(("forge-text-lint.py", [python, ".harness/kit/hooks/forge-text-lint.py"], {}, overflow, "textlint_words_over"))
        prose = ".harness/kit/scripts/check/vale-lint.py"
        if located("vale"):
            cases.append(("vale-lint.py", [python, prose, "--files", bad_registry.relative_to(root).as_posix()], {}, None, "vale_failed"))
        elif prose not in absent:
            found.append(Finding("warning", msg("verify_probe_skipped", "vale-lint.py", "vale")))
        env = dict(os.environ, PATH=os.path.expanduser("~/.local/bin") + os.pathsep + os.environ.get("PATH", ""))
        for title, command, extra, stdin, key in cases:
            if command[1] in absent or gate_off(title, command[1], off, found):
                continue
            done = run_gate(root, command, env={**env, **extra}, input=stdin)
            pattern = ".*?".join(re.escape(part) for part in re.split(r"%[sd]", templates[key]))
            try:
                verdict = json.loads(done.stdout)
            except ValueError:
                verdict = None
            if isinstance(verdict, dict):
                denied = (done.returncode == 0 and verdict.get("deny") is True
                          and re.search(pattern, str(verdict.get("reason", "")), re.S) is not None)
            else:
                denied = done.returncode == 1 and re.search(pattern, done.stdout + done.stderr, re.S) is not None
            if not denied:
                found.append(Finding("error", msg("verify_probe_failed", title, done.returncode)
                                     + "\n" + (done.stdout + done.stderr).strip()))
    return found


HARNESS_FILES = ".harness/kit/scripts/check/check-harness-files.py"


def edited(root: Path, every: list, lock: dict) -> list[Finding]:
    planned = {item.path: item for item in every if item.place == "shell"}
    installer = Installer(root, True)
    installer.shell(every, lock)
    changed = {path for path, _ in installer.report}
    index = index_modes(root)
    found = [Finding("error", msg("verify_tracked_lock", item.path)) for item in every if item.place != "shell" and item.path in index]
    for path, item in sorted(planned.items()):
        if item.role == "block":
            pair, target = markers(path, item.block), root / path
            mine = block_text(target.read_bytes(), *pair) if target.is_file() else None
            if mine != block_text(item.content, *pair):
                found.append(Finding("error", msg("verify_edited_block", path)))
        elif path in changed and item.role == "json":
            found.append(Finding("error", msg("verify_edited_json", path)))
        elif path in changed and item.role == "managed":
            found.append(Finding("error", msg("verify_edited_managed", path, item.extend or msg("verify_extend_default"))))
    return found


def installed_kit(root: Path) -> tuple[dict, dict]:
    lock = read_lock(root)
    if not lock.get("kit"):
        raise Refusal(msg("verify_no_lock", LOCK))
    kit = load_kit(HERE)
    pinned, running = lock["kit"].get("tree", ""), kit_tree(HERE)
    if lock["kit"].get("version") != kit.get("version") or pinned and running and pinned != running:
        raise Refusal(msg("verify_other_kit", lock["kit"].get("version"), pinned[:12] or "-", kit.get("version"), running[:12] or "-"))
    return lock, kit


def project_files(root: Path, every: list, project: dict) -> list[Finding]:
    lock_items = [item.path for item in every if item.place == "lock"]
    placed = {kit_path(path) for path in lock_items} | {path for path in lock_items if link_of(path)}
    tracked = set(filter(None, git(root, "ls-files", "-z", "--cached", "--others", "--exclude-standard").split("\0")))
    installed = installed_test(tracked, placed)
    found = []
    for path in sorted(path for path in tracked if path.endswith(".md") and (root / path).is_file()):
        text = (root / path).read_text(encoding="utf-8", errors="replace")
        found += [Finding("error", msg("verify_installed_link", path, number, target))
                  for number, target in installed_links(path, text, installed)]
    for path in ENTRY_LINES:
        if path == "CLAUDE.md" and "agents/claude-code" not in enabled(project):
            continue
        text = (root / path).read_text(encoding="utf-8", errors="replace") if (root / path).is_file() else ""
        found += [Finding("error", msg("verify_entry_line", path, line)) for line in unwired(path, text)]
    return found


def verify(args: argparse.Namespace) -> int:
    root = repository(args.target)
    lock, kit = installed_kit(root)
    raw = load_json(root / PROJECT, msg("no_project", root / PROJECT))
    project = effective(raw)
    catalog = load_catalog()
    findings = [Finding("error", line) for line in validate(raw, root, catalog)]
    if findings:
        return reported(lock, findings)
    if manifest_moved(root, lock):
        findings.append(Finding("error", msg("verify_manifest_moved", PROJECT, LOCK, INSTALLER)))
    findings += integrity(root, lock)
    findings += modes(root, lock, kit)
    findings += outside_blocks(root, lock)
    methodology = load_json(root / kit_path(METHODOLOGY), msg("no_methodology", root))
    rules = rule_registry(methodology, project, catalog)
    findings += registry(root, methodology, project, rules)
    findings += app_entries(root, project)
    findings += stack_files(root, project)
    findings += tools(kit, project)
    findings += remote_facts(root, project)
    hooks = git(root, "config", "--local", "--get", "core.hooksPath", check=False)
    if hooks != GITHOOKS:
        findings.append(Finding("error", msg("verify_hooks_path", hooks or "-")))
    off = disabled_gates(rules)
    every = plan(HERE, kit, catalog, project, root, lock)
    if HARNESS_FILES not in off:
        findings += edited(root, every, lock)
    findings += project_files(root, every, project)
    absent = frozenset(visible_path(path) for path in absent_paths(kit, enabled(project)))
    if not args.no_gates:
        findings += gates(root, off, absent)
        if not args.no_probes:
            findings += probes(root, project, off, absent)
    return reported(lock, findings)


def remote_facts(root: Path, project: dict) -> list[Finding]:
    from .configure import origin_parts

    origin = origin_parts(root)
    if not origin.get("path"):
        return []
    found = []
    for name, entry in ((project.get("git") or {}).get("extensions") or {}).items():
        settings = entry.get("settings") if isinstance(entry, dict) and isinstance(entry.get("settings"), dict) else {}
        server = "https://github.com" if origin["host"] == "github.com" else origin["server"]
        for key, fact in (("repo" if name == "github" else "project", origin["path"]), ("url", server)):
            if settings.get(key) and settings[key] != fact:
                found.append(Finding("warning", msg("verify_remote_fact", name, key, settings[key], fact)))
    return found


def reported(lock: dict, findings: list) -> int:
    errors = [f for f in findings if f.level == "error"]
    marks = {"error": "ERROR ", "warning": "WARN  "}
    for finding in findings:
        print(marks[finding.level] + finding.text)
    say("verify_summary", lock["kit"].get("version"), len(errors),
        sum(finding.level == "warning" for finding in findings))
    return 1 if errors else 0


def status(args: argparse.Namespace) -> int:
    root = repository(args.target)
    lock, kit = installed_kit(root)
    project = effective(load_json(root / PROJECT, msg("no_project", root / PROJECT)))
    installer = Installer(root, True)
    installer.shell(plan(HERE, kit, load_catalog(), project, root, lock), lock)
    for path, state in installer.report:
        print(f"  {state:<14} {path}")
    findings = integrity(root, lock)
    for finding in findings:
        print(("ERROR " if finding.level == "error" else "WARN  ") + finding.text)
    say("status_summary", lock["kit"].get("version"), len(installer.report), len(findings))
    return 1 if any(f.level == "error" for f in findings) else 0
