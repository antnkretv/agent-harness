#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass, replace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import script_paths  # noqa: E402
from areas import load_map, resolve  # noqa: E402
from ci_common import TASK_BASE, ROOT, UNCHECKED, bash, changed_since, executable, tool_path, forge, gate_git, get_records, git, git_run, methodology, msg, program, provisioning, rules_by_id  # noqa: E402
from manifest import app_entries, own_entries, unset_roles  # noqa: E402
from node_stack import install_roots  # noqa: E402


@dataclass
class Gate:
    rule: str
    command: list[str]
    code: bool = False
    prepare: Callable[[], None] | None = None
    docs: bool = False
    cwd: str = "."
    title: str = ""
    unset: list[str] | None = None
    tool: str = ""
    env: dict[str, str] | None = None
    role: str = ""
    off: dict | None = None
    build: bool = False
    covered: bool = False
    keep: bool = False


@dataclass
class Outcome:
    title: str
    status: str
    seconds: float = 0.0
    note: str = ""
    off: str = ""
    rule: str = ""
    code: int | None = None
    role: str = ""
    reason: str = ""
    tail: str = ""
    problem: str = ""


CHANGE_GATES = ("pipeline", "pr-issue-link", "pr-size")
BUILD_GATES = ("build-diagnostics",)
NOT_RUN = (UNCHECKED, 126, 127)
TAIL = 2000
PROBLEM = 200
LOCATED = re.compile(r"(?:[A-Za-z]:)?[^\s:]*[/\\.][^\s:]*:\d+:")
MARKED = re.compile(r"(?i)\b(?:error|failed|fail)\b|ошибк|\(\d+,\d+\): (?:error|warning)")
BANNER = re.compile(r"^(?:>|=+.*=+$|-+$)")


def kit_env() -> dict[str, str]:
    return {**os.environ, "PYTHONPATH": os.pathsep.join([*script_paths.FOLDERS, *filter(None, [os.environ.get("PYTHONPATH")])])}


def prose_needed(changed: list[str]) -> bool:
    if "off" in rules_by_id()["prose"]:
        return True
    return bool(subprocess.run([sys.executable, ".harness/kit/scripts/check/vale-lint.py", "--scope"], cwd=ROOT, input="\n".join(changed),
                          capture_output=True, text=True, encoding="utf-8", errors="replace", check=True).stdout.strip())


def secret_scan(*arguments: str, config: str = ".gitleaks.toml", docs: bool = False) -> Gate:
    return Gate("secret-scan", [*arguments, f"--config={config}", "--redact=100", "--no-banner"], docs=docs, tool="gitleaks")


def write_ignored(path: str) -> None:
    names = [name for name in gate_git("ls-files", "--others", "--ignored", "--exclude-standard", "--directory", "-z",
                                        unread=msg("gate_tree_unread")).split("\0") if name]
    pattern = "|".join(re.escape(name).replace("/", r"[/\\]") + ("" if name.endswith("/") else "$") for name in names)
    allowed = f"\n[[allowlists]]\npaths = ['''^(?:{pattern})''']\n" if names else ""
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write('[extend]\npath = ".gitleaks.toml"\n' + allowed)


def tree_scan() -> Gate:
    path = os.path.join(git("rev-parse", "--path-format=absolute", "--git-dir"), "harness-gitleaks-tree.toml")
    gate = secret_scan("dir", ".", config=path)
    gate.prepare = lambda: write_ignored(path)
    return gate


def plan(base: str, changed: list[str], docs: bool = False,
         code_changed: list[str] | None = None, stage: bool = False) -> tuple[list[Gate], list[dict]]:
    raised = resolve(changed, load_map())[0]
    code_changed = changed if code_changed is None else code_changed
    code_raised = raised if code_changed is changed else resolve(code_changed, load_map())[0]
    python = sys.executable
    scripts = ".harness/kit/scripts/check/"
    gates = [
        secret_scan("git", ".", f"--log-opts={base}..HEAD", docs=True),
        tree_scan(),
        Gate("commit-format", [python, scripts + "check-commits.py", "--base", base], docs=True),
        Gate("diagnostic-integrity", [python, scripts + "check-diagnostic-integrity.py", "--base", base]),
        Gate("text-registry", [python, scripts + "check-text-registry.py"]),
        Gate("harness-files", [python, scripts + "check-harness-files.py"], docs=True),
        Gate("workflow-shell", [python, scripts + "check-workflow-shell.py"]),
        Gate("workflow-names", [python, scripts + "check-workflow-names.py"]),
        Gate("doc-symbols", [python, scripts + "check-doc-symbols.py", "--all"], docs=True),
        Gate("docs-structure", [python, scripts + "check-docs.py", "--anchors"], docs=True),
        Gate("pipeline", [python, scripts + "check-pipeline.py"], docs=True),
        Gate("requirements-registry", [python, scripts + "check-requirements-registry.py", "--base", base], docs=True),
        Gate("test-usefulness", [python, scripts + "check-test-budget.py", "--base", base]),
        Gate("review-label", [python, scripts + "check-review-label.py"]),
        Gate("app-hooks", [python, scripts + "check-app-hooks.py"]),
        Gate("comment-layer", [python, scripts + "check-comments.py", "--all"]),
        Gate("adr-reference", [python, scripts + "check-adr-refs.py", *(["--docs"] if docs else [])], docs=True),
        Gate("tool-pins", [python, scripts + "check-tool-pins.py"]),
    ]
    if docs or "docs" in raised:
        gates.append(Gate("docs-structure", [python, scripts + "check-docs.py", "--area", "docs"], docs=True))
    if docs or "agents" in raised or "docs" in raised:
        gates.append(Gate("agent-files", [python, scripts + "check-agent-files.py"], docs=True))
    if docs:
        gates.append(Gate("prose", [python, scripts + "vale-lint.py", "--docs"], docs=True))
    elif prose_needed(changed):
        gates.append(Gate("prose", [python, scripts + "vale-lint.py", "--base", base]))
    if os.environ.get("PR_NUMBER"):
        gates.append(Gate(CHANGE_GATES[0], [python, ".harness/kit/scripts/pipeline/task-worktree.py", "ci", "--base", base]))
        gates.append(Gate(CHANGE_GATES[1], [python, scripts + "check-pr-issue-link.py"]))
        gates.append(Gate(CHANGE_GATES[2], [python, scripts + "check-pr-size.py", "--base", base]))
    gates += [Gate(rule, record["command"], docs=bool(record.get("docs")), env=kit_env())
              for rule, record in rules_by_id().items() if record.get("command")]

    apps = [app for app in get_records("apps", [])
            if stage or app.get("id") in code_raised]
    for app in apps:
        for role, entry in app_entries(app).items():
            if "gate" not in entry:
                continue
            gates.append(Gate("", [python, scripts + f"check-{entry['gate']}.py", "--app", app["id"]], code=True, role=f"{app['id']}/{role}", off=entry.get("off"),
                              title=msg("all_role_gate_title", app["id"], role, entry["gate"]), build=entry["gate"] in BUILD_GATES))
        gates += [Gate("", [bash(), "-c", entry["command"]], code=True, cwd=entry["cwd"], role=f"{app['id']}/{role}",
                       off=entry.get("off"), title=msg("all_role_title", app["id"], role, entry["command"]),
                       covered=entry.get("gate") in BUILD_GATES)
                  for role, entry in own_entries(app).items()]
        if unset := unset_roles(app):
            gates.append(Gate("", [], code=True, title=msg("all_roles_title", app["id"]), unset=unset))
    return [replace(gate, keep=True) for gate in gates] if stage else gates, apps


def label(command: list[str]) -> str:
    named = [part for part in command if part.startswith((".github/", ".harness/", "--", "git", "dir"))]
    return " ".join(os.path.basename(part) if "/" in part else part for part in named[:3])


def open_group(title: str) -> None:
    print(forge.group(title) or f"\n== {title}", flush=True)


def close_group() -> None:
    end = forge.end_group()
    if end:
        print(end, flush=True)


def first_problem(text: str) -> str:
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    for index, line in enumerate(lines):
        if line.startswith("FAIL "):
            return ": ".join([line[5:], *lines[index + 1:index + 2]])[:PROBLEM]
        if line.startswith("x ") or LOCATED.match(line):
            return line.removeprefix("x ")[:PROBLEM]
    plain = [line for line in lines if not BANNER.match(line) and not line.endswith(":")]
    return next((line for line in plain if MARKED.search(line)), next(iter(plain), ""))[:PROBLEM]


def timed(title: str, command: list[str], cwd: str, env: dict[str, str] | None = None, keep: bool = False) -> Outcome:
    open_group(title)
    started = time.monotonic()
    reason, tail, problem = "", "", ""
    try:
        done = subprocess.run([executable(command[0]), *command[1:]], cwd=cwd, env=env, check=False, stderr=subprocess.PIPE,
                              stdout=subprocess.PIPE if keep else None, text=True, encoding="utf-8", errors="replace")
        if keep:
            sys.stdout.write(done.stdout)
            sys.stdout.flush()
            tail = (done.stdout + done.stderr).strip()[-TAIL:]
            problem = first_problem(done.stdout + "\n" + done.stderr) if done.returncode else ""
        sys.stderr.write(done.stderr)
        sys.stderr.flush()
        code = done.returncode
        reason = next((line.strip() for line in done.stderr.splitlines() if line.strip()), "")
        status, note = ("passed", "") if code == 0 else ("failed", msg("exit_code", code))
    except OSError as error:
        code, status, note = 127, "error", msg("all_not_started", command[0], error.strerror)
    close_group()
    return Outcome(title, status, time.monotonic() - started, note, code=code, reason=reason, tail=tail if code else "", problem=problem)


def disabled(title: str, off: dict) -> Outcome:
    return Outcome(title, "skipped", note=off["reason"], off=off.get("module", ""))


def gate_outcome(gate: Gate, registry: dict[str, dict]) -> Outcome:
    if gate.unset is not None:
        return Outcome(gate.title, "unset", note=msg("all_roles_unset", ", ".join(gate.unset)))
    if gate.off:
        return disabled(gate.title, gate.off)
    if not gate.rule:
        outcome = timed(gate.title, gate.command, os.path.join(ROOT, gate.cwd), keep=gate.keep)
        outcome.role = gate.role
        return outcome
    title = f"{gate.rule}: {gate.title or label(gate.command)}"
    record = registry.get(gate.rule)
    if record is None:
        return Outcome(title, "error", note=msg("all_module_missing", gate.rule))
    if "off" in record:
        return disabled(title, record["off"])
    if gate.tool:
        found = program(gate.tool)
        if not found:
            return Outcome(title, "error", note=msg("all_tool_missing", gate.tool, provisioning(gate.tool)), code=127)
        gate.command = [found, *gate.command]
    if gate.prepare:
        gate.prepare()
    outcome = timed(title, gate.command, ROOT, gate.env, keep=gate.keep)
    outcome.rule = gate.rule
    return outcome


def execute(gates: list[Gate]) -> list[Outcome]:
    registry = rules_by_id()
    outcomes = []
    for place in install_roots():
        if not os.path.isdir(os.path.join(ROOT, place, "node_modules")):
            outcomes.append(timed(msg("all_npm_ci", place), ["npm", "ci", "--no-audit", "--no-fund"], os.path.join(ROOT, place)))
    outcomes += [gate_outcome(gate, registry) for gate in sorted(gates, key=lambda gate: gate.code)]
    return outcomes


def report(outcomes: list[Outcome]) -> int:
    marks = {"passed": "OK  ", "skipped": "SKIP", "failed": "FAIL", "error": "ERR ", "unset": "NONE"}
    lines = [f"{marks[o.status]} {o.title} ({o.seconds:.0f} s){' - ' + o.note if o.note else ''}" for o in outcomes]
    print("\n" + "\n".join(lines))
    off = sorted({o.off for o in outcomes if o.off})
    if off:
        print(msg("all_disabled_enable", ", ".join(off)))
    failed = [o for o in outcomes if o.status in ("failed", "error")]
    if forge.in_ci():
        for outcome in failed:
            print(forge.annotation("error", f"{outcome.title}: {outcome.note}"))
        forge.step_summary("\n".join(["```", *lines, "```", ""]))
    ran = [o for o in outcomes if o.status != "unset"]
    if failed:
        print(msg("all_failed", len(failed), len(ran)))
    return 1 if failed else 0


def staged(outcomes: list[Outcome], path: str) -> None:
    kit = {record["id"] for record in methodology("rules")}
    failed = sorted({o.rule for o in outcomes if o.rule in kit and o.status == "failed" and o.code == 1})
    roles = [o.role for o in outcomes if o.role and o.status == "failed" and o.code not in NOT_RUN]
    rest = [o for o in outcomes if o.status in ("failed", "error") and o.rule not in failed and o.role not in roles]
    unchecked = [f"{o.title} - {o.reason or o.note}" for o in rest if o.code in NOT_RUN]
    left = [f"{o.title} - {o.note}" for o in rest if o.code not in NOT_RUN]
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        json.dump({"failed": failed, "roles": roles, "unchecked": unchecked, "left": left,
                   "tails": {o.role or o.title: o.tail for o in outcomes if o.tail and (o.role in roles or o in rest)},
                   "reasons": {o.rule or o.role: f"{o.title}: {o.problem or o.note}" for o in outcomes
                               if o.rule in failed or o.role and o.role in roles}},
                  handle, ensure_ascii=False, indent=2)


def descends(rev: str) -> bool:
    return git_run("merge-base", "--is-ancestor", rev, "HEAD", check=False).returncode == 0


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", default=TASK_BASE)
    parser.add_argument("--list", action="store_true")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--since")
    scope = parser.add_mutually_exclusive_group()
    scope.add_argument("--gates-only", action="store_true")
    scope.add_argument("--tree", action="store_true")
    scope.add_argument("--docs", action="store_true")
    scope.add_argument("--change", action="store_true")
    scope.add_argument("--stage", metavar="FILE")
    args = parser.parse_args()

    if not git("rev-parse", "--verify", "--quiet", args.base, check=False):
        print(msg("all_no_base", args.base), file=sys.stderr)
        return UNCHECKED
    os.environ["HARNESS_BASE"] = args.base
    os.environ["PATH"] = tool_path()
    changed = changed_since(args.base)
    since = args.since if args.since and descends(args.since) else None
    if args.since and not since:
        print(msg("all_since_ignored", args.since))
    gates, apps = plan(args.base, changed, args.docs, changed_since(since) if since else None, bool(args.stage))
    if args.tree:
        gates = [gate for gate in gates if not gate.code]
    if args.docs:
        gates = [gate for gate in gates if gate.docs]
    if args.change:
        gates = [gate for gate in gates if gate.rule in CHANGE_GATES]
    if args.gates_only:
        apps = []
        gates = [replace(gate, command=[*gate.command, "--output"]) if gate.build else gate
                 for gate in gates if not gate.covered]
    elif args.tree or args.docs or args.change:
        apps = []
        gates = [gate for gate in gates if not gate.build]
    else:
        gates = [gate for gate in gates if not gate.covered]
    if args.list:
        planned = {"changed": len(changed), "since": since, "gates": [g.rule or g.title for g in gates if g.unset is None],
                   "apps": [app["id"] for app in apps], "unset": {g.title: g.unset for g in gates if g.unset is not None}}
        if args.json:
            print(json.dumps(planned, ensure_ascii=False))
            return 0
        print(msg("all_list_changed", planned["changed"]))
        print(msg("all_list_gates", ", ".join(planned["gates"]) or "-"))
        print(msg("all_list_apps", ", ".join(planned["apps"]) or "-"))
        for title, missing in planned["unset"].items():
            print(msg("all_list_unset", title, ", ".join(missing)))
        return 0
    outcomes = execute(gates)
    if args.stage:
        staged(outcomes, args.stage)
    return report(outcomes)


if __name__ == "__main__":
    sys.exit(main())
