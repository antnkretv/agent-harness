#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import script_paths  # noqa: E402,F401
from areas import load_map, resolve  # noqa: E402
from ci_common import BASE_BRANCH, ROOT, UNCHECKED, annotation, bash, changed_since, executable, forge, get_records, git, methodology, msg, rules_by_id, shell_scripts  # noqa: E402
from manifest import own_entries, project_solutions, unset_roles  # noqa: E402
from manifest_defaults import dotnet_apps  # noqa: E402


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
    missing: tuple[str, str] | None = None


@dataclass
class Outcome:
    title: str
    status: str
    seconds: float = 0.0
    note: str = ""
    off: str = ""
    rule: str = ""
    code: int | None = None


CHANGE_GATES = ("pipeline", "pr-issue-link", "pr-size")


def prose_needed(changed: list[str]) -> bool:
    if "off" in rules_by_id()["prose"]:
        return True
    return bool(subprocess.run([sys.executable, ".harness/kit/scripts/check/vale-lint.py", "--scope"], cwd=ROOT, input="\n".join(changed),
                          capture_output=True, text=True, encoding="utf-8", check=True).stdout.strip())


GITLEAKS_SETUP = ".harness/kit/utils/provisioning/scripts/ensure-gitleaks.sh"


def gitleaks() -> str | None:
    local = os.path.expanduser("~/.local/bin/gitleaks")
    return shutil.which("gitleaks") or (local if os.access(local, os.X_OK) else None)


def secret_scan(*arguments: str, config: str = ".gitleaks.toml", docs: bool = False) -> Gate:
    found = gitleaks()
    if not found:
        return Gate("secret-scan", [], docs=docs, missing=("gitleaks", GITLEAKS_SETUP))
    return Gate("secret-scan", [found, *arguments, f"--config={config}", "--redact=100", "--no-banner"], docs=docs)


def write_ignored(path: str) -> None:
    names = [name for name in git("ls-files", "--others", "--ignored", "--exclude-standard", "--directory", "-z").split("\0") if name]
    pattern = "|".join(re.escape(name).replace("/", r"[/\\]") + ("" if name.endswith("/") else "$") for name in names)
    allowed = f"\n[[allowlists]]\npaths = ['''^(?:{pattern})''']\n" if names else ""
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write('[extend]\npath = ".gitleaks.toml"\n' + allowed)


def tree_scan() -> Gate:
    path = os.path.join(git("rev-parse", "--path-format=absolute", "--git-dir"), "harness-gitleaks-tree.toml")
    gate = secret_scan("dir", ".", config=path)
    gate.prepare = lambda: write_ignored(path)
    return gate


FORMATTER_INPUTS = (".csharpierignore", ".editorconfig", "dotnet-tools.json")
CONFIGURATION = re.compile(r"(?:^|\s)(?:-c|--configuration)[\s=]+([\w.-]+)")


def build_configuration(app: dict) -> str:
    found = CONFIGURATION.search(app["check"])
    return found[1] if found else "Debug"


def formatter_input(path: str) -> bool:
    return path.endswith(".cs") or os.path.basename(path) in FORMATTER_INPUTS


def plan(base: str, changed: list[str], docs: bool = False,
         code_changed: list[str] | None = None, every: bool = False) -> tuple[list[Gate], list[dict]]:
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
        Gate("docs-structure", [python, scripts + "check-docs.py", "--retired-specs", "--anchors"], docs=True),
        Gate("pipeline", [python, scripts + "check-pipeline.py"], docs=True),
        Gate("requirements-registry", [python, scripts + "check-requirements-registry.py", "--base", base], docs=True),
        Gate("test-usefulness", [python, scripts + "check-test-budget.py", "--base", base]),
        Gate("review-label", [python, scripts + "check-review-label.py"]),
        Gate("shell-scripts", [bash(), scripts + "check-shell.sh", *shell_scripts()]),
        Gate("area-profiles", [python, scripts + "check-area-profiles.py"]),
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
    gates += [Gate(rule, record["command"]) for rule, record in rules_by_id().items() if record.get("command")]

    apps = [app for app in get_records("apps", [])
            if (every or app.get("id") in code_raised) and app.get("check")]
    stacks = {app.get("stack") for app in apps}
    if "node" in stacks:
        gates.append(Gate("node-adapter", [python, scripts + "check-node-adapter.py"], code=True))
    if project_solutions() and ("dotnet" in stacks or any(map(formatter_input, code_changed))):
        gates.append(Gate("dotnet-format", [python, scripts + "check-dotnet-format.py"], code=True))
    gates += [Gate("build-diagnostics", [python, scripts + "check-build-diagnostics.py", "--configuration", build_configuration(app),
                                         "--solution", app["solution"]], code=True, title=app["solution"])
              for app in dotnet_apps({"apps": apps})]
    for app in apps:
        gates += [Gate("", [bash(), "-c", entry["command"]], code=True, cwd=entry["cwd"],
                       title=msg("all_role_title", app["id"], role, entry["command"]))
                  for role, entry in own_entries(app).items()]
        if unset := unset_roles(app):
            gates.append(Gate("", [], code=True, title=msg("all_roles_title", app["id"]), unset=unset))
    return gates, apps


def label(command: list[str]) -> str:
    named = [part for part in command if part.startswith((".github/", ".harness/", "--", "git", "dir"))]
    return " ".join(os.path.basename(part) if "/" in part else part for part in named[:3])


def open_group(title: str) -> None:
    print(forge.group(title) or f"\n== {title}", flush=True)


def close_group() -> None:
    end = forge.end_group()
    if end:
        print(end, flush=True)


def timed(title: str, command: list[str], cwd: str) -> Outcome:
    open_group(title)
    started = time.monotonic()
    try:
        code = subprocess.run([executable(command[0]), *command[1:]], cwd=cwd, check=False).returncode
        status, note = ("passed", "") if code == 0 else ("failed", msg("gate_exit_code", code))
    except OSError as error:
        code, status, note = None, "error", msg("all_not_started", command[0], error.strerror)
    close_group()
    return Outcome(title, status, time.monotonic() - started, note, code=code)


def gate_outcome(gate: Gate, registry: dict[str, dict]) -> Outcome:
    if gate.unset is not None:
        return Outcome(gate.title, "unset", note=msg("all_roles_unset", ", ".join(gate.unset)))
    if not gate.rule:
        return timed(gate.title, gate.command, os.path.join(ROOT, gate.cwd))
    title = f"{gate.rule}: {gate.title or label(gate.command)}"
    record = registry.get(gate.rule)
    if record is None:
        return Outcome(title, "error", note=msg("all_module_missing", gate.rule))
    if "off" in record:
        off = record["off"]
        if not off["reason"]:
            return Outcome(title, "error", note=msg("all_disabled_no_reason", gate.rule))
        note = msg("all_disabled", off["reason"], off["replacement"]) if off["replacement"] else off["reason"]
        return Outcome(title, "skipped", note=note, off=off["module"])
    if gate.missing:
        return Outcome(title, "error", note=msg("all_tool_missing", *gate.missing))
    if gate.prepare:
        gate.prepare()
    outcome = timed(title, gate.command, ROOT)
    outcome.rule = gate.rule
    return outcome


def execute(gates: list[Gate], apps: list[dict]) -> list[Outcome]:
    registry = rules_by_id()
    outcomes = []
    if os.path.isfile(os.path.join(ROOT, "package.json")) and not os.path.isdir(os.path.join(ROOT, "node_modules")):
        outcomes.append(timed("npm ci", ["npm", "ci", "--no-audit", "--no-fund"], ROOT))
    outcomes += [gate_outcome(gate, registry) for gate in gates if not gate.code]
    for app in apps:
        outcomes.append(timed(msg("all_app_title", app["id"], app["check"]), [bash(), "-c", app["check"]],
                              os.path.join(ROOT, app["path"])))
    outcomes += [gate_outcome(gate, registry) for gate in gates if gate.code]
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
            print(annotation("error", "value_pair", outcome.title, outcome.note))
        forge.step_summary("\n".join(["```", *lines, "```", ""]))
    ran = [o for o in outcomes if o.status != "unset"]
    print(msg("all_failed", len(failed), len(ran)) if failed else msg("all_passed", len(ran)))
    return 1 if failed else 0


def staged(outcomes: list[Outcome], path: str) -> None:
    kit = {record["id"] for record in methodology("rules")}
    failed = sorted({o.rule for o in outcomes if o.rule in kit and o.status == "failed" and o.code == 1})
    left = [f"{o.title} - {o.note}" for o in outcomes if o.status in ("failed", "error") and o.rule not in failed]
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        json.dump({"failed": failed, "left": left}, handle, ensure_ascii=False, indent=2)


def descends(rev: str) -> bool:
    return subprocess.run(["git", "merge-base", "--is-ancestor", rev, "HEAD"], cwd=ROOT,
                          capture_output=True).returncode == 0


def main() -> int:
    parser = argparse.ArgumentParser(description=msg("all_cli"))
    parser.add_argument("--base", default=BASE_BRANCH, help=msg("help_base"))
    parser.add_argument("--list", action="store_true", help=msg("all_cli_list"))
    parser.add_argument("--json", action="store_true", help=msg("help_json"))
    parser.add_argument("--since", help=msg("all_cli_since"))
    scope = parser.add_mutually_exclusive_group()
    scope.add_argument("--gates-only", action="store_true",
                       help=msg("all_cli_gates_only"))
    scope.add_argument("--tree", action="store_true",
                       help=msg("all_cli_tree"))
    scope.add_argument("--docs", action="store_true",
                       help=msg("all_cli_docs"))
    scope.add_argument("--change", action="store_true",
                       help=msg("all_cli_change"))
    scope.add_argument("--stage", metavar="FILE",
                       help=msg("all_cli_stage"))
    args = parser.parse_args()

    if subprocess.run(["git", "rev-parse", "--verify", "--quiet", args.base], cwd=ROOT,
                      capture_output=True).returncode != 0:
        print(msg("all_no_base", args.base), file=sys.stderr)
        return UNCHECKED
    os.environ["HARNESS_BASE"] = args.base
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
    if args.gates_only or args.tree or args.docs or args.change:
        apps = []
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
    outcomes = execute(gates, apps)
    if args.stage:
        staged(outcomes, args.stage)
    return report(outcomes)


if __name__ == "__main__":
    sys.exit(main())
