#!/usr/bin/env python3
from __future__ import annotations

import contextlib
from datetime import datetime, timezone
import importlib.util
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if not (ROOT / ".harness").is_dir():
    ROOT = ROOT.parent

SHELL_HOOKS = (
    ".harness/kit/lib/hook.sh",
    ".harness/kit/hooks/session-start.sh",
    ".harness/kit/hooks/eslint-file.sh",
    ".harness/kit/hooks/comments-file.sh",
)

# Хуки на общей рамке: пустой ввод обязан дать объясненный пропуск, а не отказ.
FILE_GATE_HOOKS = (
    ".harness/kit/hooks/eslint-file.sh",
    ".harness/kit/hooks/comments-file.sh",
)

SHARED_LINT = ".harness/kit/hooks/forge-text-lint.py"
GATE = ".harness/kit/hooks/agent-gate.py"
SESSION_START = ".harness/kit/hooks/session-start.sh"
DISPATCH = ".harness/hooks/dispatch.py"
CLAUDE_HOOK = DISPATCH + '" '
PLAIN_HOOK = DISPATCH + " "
SESSION_ENV = ".harness/kit/utils/provisioning/scripts/session-env.sh"
NEXT_STEP = "./.harness/hooks/python.cmd .harness/kit/scripts/pipeline/pipeline-run.py next change"
AGENT_RUN = ("HARNESS_AGENT_RUN",)
# Поставщик пробы без репозитория и токена: адаптер отказывает до сети, и task-worktree.py идет дальше без сверки
# запросов.
OFFLINE = AGENT_RUN + ("GH_TOKEN", "GITLAB_TOKEN", "CI_PROJECT_PATH")
# Git-хук экспортирует адрес своего репозитория: с ним команды пробы ушли бы в настоящее дерево.
GIT_LOCATION = ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR")
SESSION_STUBS = ("ensure-stack.sh", "ensure-vale.sh", "ensure-shellcheck.sh", "ensure-gitleaks.sh", "ensure-toolchain-profile.sh", "ensure-lsp.sh", "ensure-repo-deps.sh")


def fail(message: str) -> None:
    raise AssertionError(message)


def read_json(path: Path) -> dict:
    with path.open(encoding="utf-8") as stream:
        return json.load(stream)


def commands(entries: list[dict]) -> list[str]:
    return [str(entry.get("command", "")) for entry in entries]


def run(argv: list[str], **kwargs) -> subprocess.CompletedProcess:
    """Общий запуск: кодировка и политика ошибок одни на все проверки."""
    return subprocess.run(argv, capture_output=True, text=True, encoding="utf-8",
                          errors="replace", check=False, **kwargs)


def expect_hook(entries: list[dict], needle: str, where: str) -> None:
    if not any(needle in item for item in commands(entries)):
        fail(f"{where} does not call {needle}")


def flatten(groups: list[dict]) -> list[dict]:
    return [hook for group in groups for hook in group.get("hooks", [])]


def check_configs() -> None:
    # Каталога агента может не быть: слой переносят в проект с одним агентом, и
    # там прогон обязан оставаться зеленым (.harness/kit/README.md).
    if (ROOT / ".cursor" / "hooks.json").is_file():
        codex = read_json(ROOT / ".cursor" / "hooks.json")
        if codex.get("version") != 1:
            fail(".cursor/hooks.json must use schema version 1")
        codex_hooks = codex.get("hooks", {})
        expect_hook(codex_hooks.get("preToolUse", []), PLAIN_HOOK + "forge-text-lint cursor", "Cursor preToolUse")
        expect_hook(codex_hooks.get("sessionStart", []), PLAIN_HOOK + "--fetch session-start cursor", "Cursor sessionStart")
        expect_hook(codex_hooks.get("preToolUse", []), PLAIN_HOOK + "agent-deny cursor", "Cursor preToolUse")
        for event in ("beforeSubmitPrompt", "preToolUse", "stop"):
            expect_hook(codex_hooks.get(event, []), PLAIN_HOOK + "agent-gate cursor", "Cursor " + event)

    if (ROOT / ".codex" / "hooks.json").is_file():
        native = read_json(ROOT / ".codex" / "hooks.json").get("hooks", {})
        expect_hook(flatten(native.get("SessionStart", [])), "--fetch session-start codex", "Codex SessionStart")
        for event in ("UserPromptSubmit", "PreToolUse", "Stop"):
            expect_hook(flatten(native.get(event, [])), "agent-gate codex", "Codex " + event)
        if any("--fetch" in str(hook) for hook in flatten(native.get("UserPromptSubmit", []))):
            fail("Codex UserPromptSubmit must not install the kit: the layer is placed by SessionStart")

    if (ROOT / ".claude").is_dir():
        claude_hooks = read_json(ROOT / ".claude" / "settings.json").get("hooks", {})
        expect_hook(flatten(claude_hooks.get("PreToolUse", [])), CLAUDE_HOOK + "forge-text-lint claude", "Claude PreToolUse")
        expect_hook(flatten(claude_hooks.get("SessionStart", [])), CLAUDE_HOOK + "--fetch session-start claude", "Claude SessionStart")
        for event in ("UserPromptSubmit", "PreToolUse", "Stop"):
            expect_hook(flatten(claude_hooks.get(event, [])), CLAUDE_HOOK + "agent-gate claude", "Claude " + event)
        # Хук ESLint подключает адаптер node вместе с его конфигами: без них проверять файлу нечем.
        adapted = (ROOT / ".harness" / "kit" / "lib" / "eslint-boundaries.js").is_file()
        for hook in FILE_GATE_HOOKS:
            if adapted or "eslint" not in hook:
                expect_hook(flatten(claude_hooks.get("PostToolUse", [])), CLAUDE_HOOK + Path(hook).stem, "Claude PostToolUse")


def probe_env(drop: tuple[str, ...] = (), **extra: str) -> dict[str, str]:
    return {**{name: value for name, value in os.environ.items() if name not in GIT_LOCATION + drop}, **extra}


def run_python(path: str, payload: str, *args: str, root: Path = ROOT,
               drop: tuple[str, ...] = ()) -> tuple[int, str, str]:
    environment = probe_env(drop, PYTHONIOENCODING="utf-8")
    result = run([sys.executable, str(root / path), *args], cwd=root, env=environment, input=payload)
    return result.returncode, result.stdout.strip(), result.stderr.strip()


def find_shell() -> str | None:
    sys.path.insert(0, str(ROOT / ".harness" / "kit" / "lib"))
    from executables import bash as find_bash

    return shutil.which(find_bash())


def platform_copy(work: str) -> Path:
    """Копия слоя во временном каталоге: проба ломает движок и ведет сессию, не трогая дерево проекта."""
    repo = Path(work).resolve() / "repo"
    shutil.copytree(ROOT / ".harness", repo / ".harness", ignore=shutil.ignore_patterns("__pycache__", "obj", "bin"))
    return repo


def expect_silent(path: str, payload: str, *args: str) -> None:
    code, stdout, stderr = run_python(path, payload, *args)
    if code != 0 or stdout or stderr:
        fail(f"{path} must allow silently: exit={code}, stdout={stdout!r}, stderr={stderr!r}")


def expect_json(path: str, payload: str, *args: str) -> dict:
    code, stdout, stderr = run_python(path, payload, *args)
    if code != 0 or stderr:
        fail(f"{path} failed: exit={code}, stderr={stderr!r}")
    try:
        return json.loads(stdout)
    except json.JSONDecodeError as error:
        fail(f"{path} returned invalid JSON: {stdout!r} ({error})")


def load_file(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def text_rules():
    """Правила текста площадки - lib/text_gate, который хук forge-text-lint загружает со своим sys.path."""
    load_file("shared_forge_text_lint", ROOT / SHARED_LINT)
    return sys.modules["text_gate"]


def check_text_lint() -> None:
    long_title = "проверка порога заголовка " * 6
    lint = text_rules()
    tools = lint.forge.tools
    long_body = "проверка " * 101
    long_message = "fix: заголовок\n\n" + long_body

    ignored = json.dumps({"tool_name": "Read", "tool_input": {"title": long_title}})
    empty = json.dumps({"tool_name": tools.prefix + "get_issue", "tool_input": {"issue_number": 1}})
    denied = json.dumps({
        "tool_name": tools.prefix + tools.comments[0],
        "tool_input": {"message": long_message},
    })

    for payload in ("not-json", ignored, empty):
        expect_silent(SHARED_LINT, payload)
    for agent in ("claude", "cursor"):
        expect_silent(SHARED_LINT, empty, agent)

    # Отказ сверяется с сообщением реестра по ключу, а не с его формулировкой.
    words_over = lint.msg("textlint_words_over", "message", len(long_body.split()), lint.WORD_CAPS["commit"])
    neutral = expect_json(SHARED_LINT, denied)
    if neutral.get("deny") is not True or words_over not in neutral.get("reason", ""):
        fail("shared forge text hook did not return its neutral deny contract")

    claude_result = expect_json(SHARED_LINT, denied, "claude").get("hookSpecificOutput", {})
    if claude_result.get("hookEventName") != "PreToolUse" or claude_result.get("permissionDecision") != "deny":
        fail("forge text hook did not return a Claude PreToolUse deny")

    cursor_result = expect_json(SHARED_LINT, denied, "cursor")
    if cursor_result.get("permission") != "deny" or not cursor_result.get("user_message"):
        fail("forge text hook did not return a Cursor preToolUse deny")


def check_close_gate() -> None:
    """Закрытие запроса в обход forge.py close-change: отказ инструменту площадки, CLI и API у каждого агента."""
    tools = text_rules().forge.tools
    refused = [{"tool_name": "Bash", "tool_input": {"command": command}} for command in (
        "gh pr close 5", "cd repo && glab mr close 5 --yes",
        "gh api -X PATCH repos/o/r/pulls/5 -f state=closed",
        "curl -X PUT -d state_event=close https://forge.example/api/v4/projects/1/merge_requests/5")]
    allowed = [{"tool_name": "Bash", "tool_input": {"command": command}} for command in (
        "./.harness/hooks/python.cmd .harness/kit/lib/forge.py close-change 5 --body-file note.md",
        "grep -rn 'gh pr close' docs")]
    if tools and tools.close:
        name = tools.prefix + tools.close.action
        refused.append({"tool_name": name, "tool_input": {tools.close.field: tools.close.value}})
        allowed.append({"tool_name": name, "tool_input": {tools.close.field: "open"}})
    for agent in ("claude", "codex", "cursor"):
        for payload in refused:
            code, stdout, _ = run_python(GATE, json.dumps(payload), agent, "tool")
            if code or '"deny"' not in stdout or "close-change" not in stdout:
                fail(f"{agent}: agent gate let a change close bypass forge.py close-change: {payload}")
        for payload in allowed:
            code, stdout, _ = run_python(GATE, json.dumps(payload), agent, "tool")
            if code or '"deny"' in stdout:
                fail(f"{agent}: agent gate refused an allowed call: {payload}")


def check_release_merge() -> None:
    """Release PR в Ready с зеленым Check вливает агент только при --merge agent: без флага сессия ждет человека,
    красный Check ведет к правке, а не к мержу."""
    sys.path.insert(0, str(ROOT / ".harness" / "kit" / "scripts"))
    import script_paths  # noqa: F401
    import facts_release
    import pipeline_next
    from types import SimpleNamespace

    context = facts_release.check_context()
    pull = SimpleNamespace(number=7, head_sha="a" * 40, draft=False, state="open", head="develop")
    forge = facts_release.forge
    saved = (facts_release.head_checks, forge.change_link, forge.change_ref)
    try:
        forge.change_link = forge.change_ref = lambda number: f"#{number}"
        for merge, state, expected in (("agent", "success", "release-merge"), ("", "success", "release-wait"),
                                       ("human", "success", "release-wait"), ("agent", "failure", "release-fix")):
            facts_release.head_checks = lambda sha, state=state: {
                context: SimpleNamespace(name=context, state=state, kind="job", url="")}
            entry = {"pipeline": "release", **({"merge": merge} if merge else {})}
            release = pipeline_next.MainSession(ROOT, {"session": "probe-release", "entry": entry, "acks": {}})
            release.__dict__.update(pull=pull)
            found = release.walk(release.steps[1:3]).id
            if found != expected:
                fail(f"release PR with --merge {merge or '-'} and Check {state} must lead to {expected}, got {found}")
    finally:
        facts_release.head_checks, forge.change_link, forge.change_ref = saved


def check_base_red() -> None:
    """Красный Check, чьи упавшие гейты падают и на базе PR, ведет шаг gates к отчету человеку; новый упавший
    гейт или база без результатов - к правке. Гейты задания берутся из сводки check-all.py в журнале: у GitHub Check -
    одно задание со всеми гейтами."""
    sys.path.insert(0, str(ROOT / ".harness" / "kit" / "scripts"))
    import script_paths  # noqa: F401
    import facts_review
    from types import SimpleNamespace

    context = facts_review.check_context()
    forge = facts_review.forge
    saved = facts_review.head_checks

    def summary(gates: set[str]) -> str:
        return "\n".join(f"2026-01-01T00:00:00Z FAIL {gate} (3 s)" for gate in sorted(gates))
    try:
        for head, base, expected in (({"lint"}, {"lint"}, "end"), ({"lint", "test"}, {"lint"}, "act"), ({"lint"}, set(), "act")):
            gates = {"head": head, "base": base}
            facts_review.head_checks = lambda sha, gates=gates: {context: SimpleNamespace(
                name=context, state="failure" if gates[sha] else "success", kind="job", url=sha)}
            forge.job_log = lambda url, gates=gates: summary(gates[url])
            found = facts_review.verified(SimpleNamespace(head="head", state={}, pull=SimpleNamespace(number=7, base_sha="base")),
                                          {}, {})
            if found.kind != expected:
                fail(f"Check failed in {sorted(head)} with base failed in {sorted(base)} must lead to {expected}, got {found.kind}")
    finally:
        facts_review.head_checks = saved
        vars(forge).pop("job_log", None)


def check_queued_check() -> None:
    """Check в очереди без старта ведет шаг gates к отчету человеку после срока ожидания, а не к новым ожиданиям.
    Первый взгляд на очередь и перезапуск Check (новое задание) начинают срок заново, запущенный Check ждут."""
    sys.path.insert(0, str(ROOT / ".harness" / "kit" / "scripts"))
    import script_paths  # noqa: F401
    import facts_review
    from process_config import fallback
    from types import SimpleNamespace

    name = facts_review.check_context()
    saved = facts_review.head_checks
    limit = fallback("waitMinutes") * 60
    since = "2026-01-01T00:00:00Z"
    old = {"head": "head", "url": "run/1", "since": since}
    try:
        for memory, url, queued, expected, kept in (
                ({}, "run/1", True, "wait", True), (old, "run/2", True, "wait", True),
                (old, "run/1", True, "end", False), (old, "run/1", False, "wait", False)):
            facts_review.head_checks = lambda sha, url=url, queued=queued: {name: SimpleNamespace(
                name=name, state="pending", kind="job", url=url, queued=queued)}
            facts = {"check_queued": dict(memory)} if memory else {}
            context = SimpleNamespace(head="head", state={}, pull=SimpleNamespace(number=7, base_sha=""), keep=facts.update,
                                      remembered=lambda key, default=None, facts=facts: facts.get(key, default),
                                      now=lambda: "2026-01-02T00:00:00Z",
                                      clock=lambda: facts_review.moment(since) + limit + 60)
            found = facts_review.verified(context, {}, {})
            recorded = facts.get("check_queued", {}).get("url") == url and facts["check_queued"]["since"] != since
            if found.kind != expected or recorded != kept:
                fail(f"Check {url} queued={queued} after {memory or 'nothing'} must lead to {expected} "
                     f"and {'record' if kept else 'keep'} the queue start, got {found.kind}")
        for checks, expected in (("none", None), ("local", "executor")):
            found = facts_review.verified(SimpleNamespace(state={"entry": {"checks": checks}}), {}, {})
            if (found and found.kind) != expected:
                fail(f"--checks {checks} must lead the gates step to {expected}, got {found and found.kind}")
    finally:
        facts_review.head_checks = saved


def check_rewritten_base() -> None:
    """Подлив базы: движение вперед - merge, переписанная база - rebase --onto от прежней базы (по reflog или baseSha
    копии), а push ветки после переноса - с --force-with-lease, который агенты CI не запрещают. Рабочая копия с
    комплектом другой версии, чем в ее lock.json, ставит его заново."""
    sys.path.insert(0, str(ROOT / ".harness" / "kit" / "scripts"))
    import script_paths  # noqa: F401
    import ci_common
    import facts_change
    from types import SimpleNamespace

    with tempfile.TemporaryDirectory() as folder:
        repo = Path(folder)
        env = {key: value for key, value in os.environ.items() if key not in GIT_LOCATION}

        def git(*args: str) -> str:
            done = run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args], cwd=repo, env=env)
            if done.returncode:
                fail(f"git {' '.join(args)}: {done.stderr}")
            return done.stdout.strip()

        def commit(name: str) -> str:
            (repo / name).write_text(name, encoding="utf-8")
            git("add", "--", name)
            git("commit", "-q", "-m", name)
            return git("rev-parse", "HEAD")

        git("init", "-q", "-b", "main")
        root = commit("root")
        old = commit("old")
        git("update-ref", "-m", "fetch", "refs/remotes/origin/base", old)
        git("switch", "-q", "-c", "task")
        task = commit("task")
        git("update-ref", "-m", "push", "refs/remotes/origin/task", task)
        context = SimpleNamespace(data={"base": "origin/base", "branch": "task"}, path=repo, committed=True, pull=None)

        def offered(fact, expected: str, **values: str) -> None:
            context.head = git("rev-parse", "HEAD")
            found = fact(context, {}, {})
            if (found and found.variant) != expected or values and {key: found.values.get(key) for key in values} != values:
                fail(f"{fact.__name__} must offer {expected} {values}, got {found and (found.variant, found.values)}")

        git("switch", "-q", "--detach", old)
        git("update-ref", "-m", "fetch", "refs/remotes/origin/base", commit("forward"))
        git("switch", "-q", "task")
        offered(facts_change.merged_base, "merge")
        git("switch", "-q", "--detach", root)
        git("update-ref", "-m", "fetch", "refs/remotes/origin/base", commit("rewritten"))
        git("switch", "-q", "task")
        offered(facts_change.merged_base, "rebase", OldBase=old[:12])
        (repo / git("rev-parse", "--git-path", "logs/refs/remotes/origin/base")).unlink()
        context.data["baseSha"] = old
        offered(facts_change.merged_base, "rebase", OldBase=old[:12])
        git("rebase", "-q", "--onto", "origin/base", old)
        offered(facts_change.merged_base, None)
        offered(facts_change.pushed, "rewritten")
        git("update-ref", "-m", "push", "refs/remotes/origin/task", "HEAD~1")
        offered(facts_change.pushed, "push")
        git("update-ref", "-m", "push", "refs/remotes/origin/task", "HEAD")
        git("switch", "-q", "--detach", "HEAD~1")
        offered(facts_change.pushed, "pull")
        git("switch", "-q", "task")
        rewritten = git("rev-parse", "origin/base")
        git("update-ref", "-m", "fetch", "refs/remotes/origin/base", root)
        git("update-ref", "-m", "fetch", "refs/remotes/origin/base", rewritten)
        git("update-ref", "-m", "fetch", "refs/remotes/origin/base", root)
        offered(facts_change.merged_base, "rebase", OldBase=rewritten[:12])
        git("rebase", "-q", "--onto", "origin/base", rewritten)
        offered(facts_change.merged_base, None)

        record = repo / git("rev-parse", "--git-path", "harness/installed.json")
        record.parent.mkdir(parents=True, exist_ok=True)
        record.write_text(json.dumps({"kit": "tree-a", "files": {}}), encoding="utf-8")
        (repo / ".harness" / "project").mkdir(parents=True)
        for pinned, stale in (("tree-a", False), ("tree-b", True)):
            (repo / ci_common.LOCK).write_text(json.dumps({"kit": {"tree": pinned}}), encoding="utf-8")
            if ci_common.kit_stale(str(repo)) != stale:
                fail(f"lock.json kit {pinned} against placed tree-a must {'' if stale else 'not '}be stale")

    sys.path.insert(0, str(ROOT / ".harness" / "kit" / "lib"))
    import agent_hook
    import fnmatch
    from permission_policy import cursor_deny

    def claude(rule: str, command: str) -> bool:
        prefix = rule[5:-1].removesuffix(":*")
        if prefix != rule[5:-1]:
            return command == prefix or command.startswith(prefix + " ")
        return fnmatch.fnmatchcase(command, prefix) if "*" in prefix else command == prefix

    def cursor(rule: str, command: str) -> bool:
        binary, _, arguments = rule[6:-1].partition(":")
        name, _, rest = command.partition(" ")
        return name == binary and fnmatch.fnmatchcase(rest, arguments)

    runners = read_json(ROOT / ".harness" / "kit" / "methodology.json")["runners"]
    for name in ("issue-agent", "alert-triage"):
        deny = runners[name]["tools"]["deny"]
        shells = [rule for rule in deny if rule.startswith("Bash(")]
        for command, refused in (("git push --force-with-lease --force-if-includes origin HEAD:task", False),
                                 ("git push --force", True), ("git push --force origin task", True), ("git push -f", True)):
            for form, hit in (("hook", bool(agent_hook.refused(deny, "bash", {"command": command}))),
                              ("claude", any(claude(rule, command) for rule in shells)),
                              ("cursor", any(cursor(rule, command) for rule in cursor_deny(",".join(deny))
                                             if rule.startswith("Shell(")))):
                if hit != refused:
                    fail(f"{name} {form} deny must {'' if refused else 'not '}refuse {command!r}")


def check_pipeline_deny() -> None:
    """В сессии конвейера настоящий agent-deny за dispatch.py отказывает на запрет методологии и на способ мержа."""
    environment = probe_env(PYTHONIOENCODING="utf-8", HARNESS_AGENT_RUN="1")
    declared = read_json(ROOT / ".harness" / "kit" / "methodology.json")["policies"]["permissions"]["deny"]
    shells = [record["bash"] for record in declared]
    for agent in ("claude", "codex", "cursor"):
        key = "conversation_id" if agent == "cursor" else "session_id"
        for command in (*shells, *("cd . && " + shell for shell in shells), "gh pr merge 1 --rebase"):
            given = json.dumps({key: "probe-piped", "tool_name": "Bash", "tool_input": {"command": command}})
            done = run([sys.executable, str(ROOT / DISPATCH), "agent-deny", agent], cwd=ROOT, env=environment, input=given)
            if not (done.returncode == 2 or '"deny"' in done.stdout):
                fail(f"{agent}: agent-deny must refuse {command!r} in the pipeline: {done.returncode} {done.stdout!r}")


def check_merge_gate() -> None:
    """Способ мержа по направлению: отказ на неверный способ у инструмента площадки и gh pr merge в каждом направлении."""
    sys.path.insert(0, str(ROOT / ".harness" / "kit" / "scripts"))
    import script_paths  # noqa: F401
    import merge_policy

    release, base = merge_policy.release_branches()
    pulls = {"1": ("feature/probe", base), "2": ("fix/probe", release), "3": (base, release),
             "4": (merge_policy.CUT_PREFIX + "v9.9.9", release), "5": (release, base),
             "6": (merge_policy.BACK_PREFIX + "v9.9.9", base)}
    declared = read_json(ROOT / ".harness" / "kit" / "methodology.json")["processes"]
    task, cut, back = (next(step["method"] for step in declared[name]["steps"] if step["id"] == "merge")
                       for name in ("merge", "release-merge", "release-back-merge"))
    wanted = {"1": task, "2": task, "3": cut, "4": cut, "5": back, "6": back}
    method = registry(".harness/kit/messages.env", "perms_merge_method")
    tools = merge_policy.forge.tools
    for number, right in wanted.items():
        wrong = "merge" if right == "squash" else "squash"
        calls = [("bash", {"command": f"gh pr merge {number} --{method_word}"}) for method_word in (wrong, right)]
        if tools and tools.merge:
            name = re.sub(r"[^a-z]", "", (tools.prefix + tools.merge.action).lower())
            calls += [(name, {tools.merge.number: int(number), tools.merge.method: value}) for value in (wrong, right)]
        for index, (name, inputs) in enumerate(calls):
            found = merge_policy.refusal(name, inputs, ROOT, name == "bash", pulls.get)
            if index % 2 == 0 and not method.fullmatch(found):
                fail(f"merge gate must refuse {wrong} for {pulls[number][0]} -> {pulls[number][1]}: {name} {inputs}")
            if index % 2 and found:
                fail(f"merge gate must allow {right} for {pulls[number][0]} -> {pulls[number][1]}: {found}")
    if merge_policy.refusal("bash", {"command": "gh pr merge 1"}, ROOT, True, pulls.get) == "":
        fail("merge gate must refuse gh pr merge without an explicit method into the base branch")
    unknown = registry(".harness/kit/messages.env", "perms_merge_unknown")
    if not unknown.fullmatch(merge_policy.refusal("bash", {"command": f"gh pr merge 99 --{task}"}, ROOT, True, pulls.get)):
        fail("merge gate must refuse gh pr merge of a PR the code host does not know")

    def slow(reference: str) -> tuple[str, str] | None:
        time.sleep(0.4)
        return pulls.get(reference)

    both = f"gh pr merge 1 --{task} && gh pr merge 3 --{cut}"
    if not merge_policy.refusal("bash", {"command": both}, ROOT, True, slow, seconds=0.6):
        fail("merge gate must refuse once one deadline for the whole hook call is spent")


def check_findings_gate() -> None:
    """Отсрочка находки: отказ на объявлении, пропуск на цитате и на оговорке."""
    methodology = read_json(ROOT / ".harness" / "kit" / "methodology.json")
    findings, tokens = methodology["policies"]["findings"], methodology["tokens"]
    waiver = tokens["findingsWaiver"]
    phrase = "отдельной задачей"
    if phrase not in findings["defer"]:
        print("SKIP findings gate: словаря отсрочки в манифесте нет")
        return

    lint = text_rules()
    import text_data

    tools = lint.forge.tools
    signature = next(iter(lint.signatures()), "")

    def payload(body: str, tool: str = "", template: str = "comment/note", data: dict | None = None) -> str:
        record = text_data.mark(template, {**(data or {}), "Digest": text_data.digest(body)})
        return json.dumps({"tool_name": tool or tools.prefix + tools.comments[0],
                           "tool_input": {"body": body + "\n\n" + record + "\n\n" + signature}})

    announced = f"Правка чинит отбор проходов. Найденную опечатку в скрипте беру {phrase}."
    denied = expect_json(SHARED_LINT, payload(announced))
    # Документ правила сверяется с объявленным, а не с копией строки в тесте.
    if denied.get("deny") is not True or findings["doc"] not in denied.get("reason", ""):
        fail("shared forge text hook did not refuse a deferred finding")

    expect_silent(SHARED_LINT, payload(f"{announced}\n{waiver} #12"))
    expect_silent(SHARED_LINT, payload(f"> беру {phrase}\n\nНет, чиню здесь же."))
    # Тело задачи - место, где отложенное живет по праву.
    expect_silent(SHARED_LINT, payload(announced, tools.prefix + tools.documents[0]))

    # Вердикт круга пишет ревьюер: отказ от совета его словами автору не переписать.
    mark = tokens["localRound"]
    marker = next(iter(tokens["passMarkers"].values()))
    expect_silent(SHARED_LINT, payload(f"{marker}. {mark}\n\n{announced}", template="review/verdict",
                                       data={"ReviewMode": mark}))


def check_marker_gate() -> None:
    """Текст агента без маркера данных и текст, правленый после render, получают отказ."""
    lint = text_rules()
    import text_data

    tools = lint.forge.tools
    signature = next(iter(lint.signatures()), "")
    text = "Проверка маркера данных."
    record = text_data.mark("comment/note", {"Digest": text_data.digest(text)})

    def payload(body: str) -> str:
        return json.dumps({"tool_name": tools.prefix + tools.comments[0],
                           "tool_input": {"body": body + "\n\n" + signature}})

    expect_silent(SHARED_LINT, payload(text + "\n\n" + record))
    for body, expected in ((text, lint.msg("textlint_unmarked", "body")),
                           ("Правка. " + text + "\n\n" + record, lint.msg("textlint_altered", "body", "comment/note"))):
        denied = expect_json(SHARED_LINT, payload(body))
        if denied.get("deny") is not True or expected not in denied.get("reason", ""):
            fail("shared forge text hook did not refuse an unmarked or altered agent text")


def shape(text: str, placeholder: re.Pattern[str]) -> re.Pattern[str]:
    """Текст с подстановками как шаблон сверки: подстановка совпадает с любым текстом."""
    return re.compile(".*".join(map(re.escape, placeholder.sub("\0", text).split("\0"))), re.DOTALL)


def registry(path: str, key: str) -> re.Pattern[str]:
    """Сообщение реестра как шаблон: отказ сверяется с ключом."""
    sys.path.insert(0, str(ROOT / ".harness" / "kit" / "lib"))
    from message_format import load

    template = load(str(ROOT / path)).get(key)
    if template is None:
        fail(f"{path} has no message {key}")
    return shape(template, re.compile(re.escape("%s")))


def instruction(name: str) -> re.Pattern[str]:
    """Промпт как шаблон: отказ сверяется с файлом промпта, подстановка - в форме движка text_templates."""
    sys.path.insert(0, str(ROOT / ".harness" / "kit" / "scripts"))
    import script_paths  # noqa: F401
    import text_templates

    path = ROOT / text_templates.PROMPTS / f"{name}.md"
    return shape(path.read_text(encoding="utf-8").rstrip("\n"), text_templates.Prompt.pattern)


def check_agent_branches() -> None:
    """Вне конвейера commit-msg сессию агента не проверяет; в копии задачи ставит Task-Branch, а pre-push
    отклоняет чужую ветку."""
    if not shutil.which("git"):
        print("SKIP agent branches: git is unavailable")
        return
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as work:
        repo = platform_copy(work)
        (repo / "file.txt").write_text("probe\n", encoding="utf-8")
        for command in (["init", "-q", "-b", "develop"], ["add", "file.txt"],
                        ["-c", "user.name=probe", "-c", "user.email=probe@example.invalid", "-c", "core.hooksPath=",
                         "commit", "-q", "-m", "chore: probe"]):
            if run(["git", *command], cwd=repo, env=probe_env()).returncode != 0:
                fail(f"agent branch probe repository: git {command[0]} failed")
        script = str(repo / ".harness/kit/scripts/pipeline/task-worktree.py")
        message = repo / ".git" / "probe-message"
        head = run(["git", "rev-parse", "HEAD"], cwd=repo, env=probe_env()).stdout.strip()

        def check(branch: str) -> tuple[subprocess.CompletedProcess, subprocess.CompletedProcess, str]:
            run(["git", "switch", "-q", "-C", branch], cwd=repo, env=probe_env())
            environment = probe_env(AGENT_RUN, PYTHONIOENCODING="utf-8")
            message.write_text("chore: probe\n", encoding="utf-8")
            committed = run([sys.executable, script, "check", "--message", str(message)], cwd=repo, env=environment)
            pushed = run([sys.executable, script, "check", "--push"], cwd=repo, env=environment,
                         input=f"refs/heads/{branch} {head} refs/heads/probe-foreign {'0' * 40}\n")
            return committed, pushed, message.read_text(encoding="utf-8")

        committed, pushed, text = check("chore/probe-task")
        if committed.returncode != 0 or "Task-Branch" in text or pushed.returncode != 0:
            fail(f"hooks must stay silent for an agent outside the pipeline: {committed.stderr.strip()} {pushed.stderr.strip()}")
        branch = "chore/probe-held"
        run(["git", "switch", "-q", "-C", branch], cwd=repo, env=probe_env())
        probe = ("import sys; sys.path.insert(0, '.harness/kit/scripts'); import script_paths; "
                 "from task_workspace import Workspace; print(Workspace('.').paths(sys.argv[1])[0])")
        record = Path(run([sys.executable, "-c", probe, branch], cwd=repo, env=probe_env()).stdout.strip())
        record.write_text(json.dumps({"branch": branch, "path": str(repo), "phase": "active"}), encoding="utf-8")
        committed, pushed, text = check(branch)
        if committed.returncode != 0 or f"Task-Branch: {branch}" not in text:
            fail(f"commit-msg must mark Task-Branch in a held task copy: {committed.stderr.strip()}")
        if pushed.returncode == 0:
            fail("pre-push must refuse a foreign branch from a held task copy")


def check_session_gate() -> None:
    """Гейт сессии на настоящих входах: каждый отказ идет парой с чистым входом, сбой движка сессию не отпускает."""
    if not shutil.which("git"):
        print("SKIP session gate: git is unavailable")
        return
    led, free = "probe-led-session", "probe-free-session"

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as work:
        repo = platform_copy(work)
        # Копию выделяет настоящий task-worktree.py: origin - локальный bare-репозиторий, трекера нет, а поставщик
        # без репозитория в сеть не ходит.
        manifest = read_json(repo / ".harness" / "project" / "manifest.json")
        modules = manifest.setdefault("modules", {})
        for holder in modules.get("forge", {}).get("extensions", {}).values():
            settings = holder.get("settings", {})
            settings.update({key: "" for key in ("repo", "project") if key in settings})
        modules.pop("tracker", None)
        (repo / ".harness" / "project" / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")
        base = manifest.get("git", {}).get("baseBranch", "main")
        origin = Path(work) / "origin.git"
        (repo / "file.txt").write_text("probe\n", encoding="utf-8")
        for command in (["init", "-q", "--bare", str(origin)], ["init", "-q", "-b", base], ["add", "file.txt"],
                        ["-c", "user.name=probe", "-c", "user.email=probe@example.invalid", "-c", "core.hooksPath=",
                         "commit", "-q", "-m", "chore: probe"], ["remote", "add", "origin", str(origin)],
                        ["-c", "core.hooksPath=", "push", "-q", "origin", base]):
            done = run(["git", *command], cwd=repo, env=probe_env())
            if done.returncode != 0:
                fail(f"session gate probe repository: git {command[0]} failed: {done.stderr.strip()}")

        def tool(name: str, *args: str) -> str:
            code, stdout, stderr = run_python(".harness/kit/scripts/pipeline/" + name, "", *args, root=repo, drop=OFFLINE)
            if code != 0:
                fail(f"session gate probe: {name} {' '.join(args)} failed: {stderr or stdout}")
            return stdout

        def hook(event: str, payload: dict, agent: str = "claude") -> tuple[dict, str]:
            code, stdout, stderr = run_python(GATE, json.dumps(payload), agent, event, root=repo, drop=OFFLINE)
            if code != 0:
                fail(f"session gate {event} hook failed: exit={code}, stderr={stderr!r}")
            return (json.loads(stdout) if stdout else {}), stderr

        def edit(path: Path, session: str = led) -> tuple[dict, str]:
            return hook("tool", {"session_id": session, "tool_name": "Edit", "tool_input": {"file_path": str(path)}})

        def allowed(result: tuple[dict, str], case: str) -> None:
            if result != ({}, ""):
                fail(f"session gate must allow silently: {case}: {result!r}")

        def refused(result: tuple[dict, str], expected: re.Pattern[str], case: str) -> str:
            output = result[0].get("hookSpecificOutput", {})
            reason = output.get("permissionDecisionReason", "")
            if output.get("permissionDecision") != "deny" or not expected.fullmatch(reason):
                fail(f"session gate must refuse: {case}: {result!r}")
            return reason

        allowed(edit(repo / "file.txt"), "session outside the pipeline")
        allowed(hook("tool", {"session_id": led, "tool_name": "Bash", "tool_input": {"command": NEXT_STEP}}),
                "first pipeline call")
        refused(edit(repo / "file.txt"), instruction("steps/develop/claim/claim"), "edit before claim")

        # Условия входа задает сообщение человека, которое начинается с вызова скилла: остальное их не меняет.
        asked = "probe-entry-session"
        call = "/" + Path(read_json(repo / ".harness" / "kit" / "methodology.json")["processes"]["develop"]["doc"]).parent.name
        flags = " --base probe-base --review local --rounds 1 --merge agent"

        def conditions() -> str:
            return tool("pipeline-run.py", "next", "change", "--session", asked).splitlines()[-1]

        hook("prompt", {"session_id": asked, "prompt": "/probe " + call + flags})
        hook("tool", {"session_id": asked, "tool_name": "Bash", "tool_input": {"command": NEXT_STEP}})
        if re.search(r"probe-base|\bagent\b", conditions()):
            fail("session gate must ignore entry flags that do not open a human message")
        hook("prompt", {"session_id": asked, "prompt": call + flags + " task --merge human"})
        if not re.search(r"probe-base\b.*\blocal\b.*\b1\b.*\bagent\b", conditions()):
            fail("session gate must take entry flags from a human message that starts with the skill call")
        hook("prompt", {"session_id": asked, "prompt": call + " --rounds abc task"})
        code, _, stderr = run_python(".harness/kit/scripts/pipeline/pipeline-run.py", "", "next", "change", "--session",
                                     asked, root=repo, drop=OFFLINE)
        if code == 0 or "--rounds abc" not in stderr:
            fail(f"session gate must refuse --rounds abc: exit={code}, stderr={stderr!r}")
        allowed(edit(repo / "file.txt", free), "same edit from a session outside the pipeline")

        copy = Path(json.loads(tool("task-worktree.py", "start", "--type", "chore", "--key", "probe", "--session", led, "--json"))["path"])
        refused(edit(copy / "file.txt"), instruction("steps/develop/clarify/ask"), "edit before clarify")
        tool("pipeline-run.py", "next", "change", "--session", led, "--clarified")
        allowed(edit(copy / "file.txt"), "edit in the task copy after clarify")
        refused(edit(repo / "file.txt"), instruction("session/wrong-copy"), "edit outside the task copy")

        # Завершенная задача: новое сообщение человека уходит свежему исполнителю ровно с условиями последнего вызова.
        ended = "probe-ended-session"
        inherited = call + " --base probe-base --review local --merge agent"
        hook("prompt", {"session_id": ended, "prompt": inherited + " task"})
        hook("tool", {"session_id": ended, "tool_name": "Bash", "tool_input": {"command": NEXT_STEP}})
        tool("pipeline-run.py", "next", "change", "--session", ended)
        sys.path.insert(0, str(repo / ".harness" / "kit" / "lib"))
        from agent_hook import session_file
        tombstone = session_file(repo, ended)
        tombstone.write_text(json.dumps({**read_json(tombstone), "done": "probe"}), encoding="utf-8")
        delegate = instruction("session/delegate")
        told, _ = hook("prompt", {"session_id": ended, "prompt": "next task", "permission_mode": "acceptEdits"})
        if not delegate.fullmatch(told.get("hookSpecificOutput", {}).get("additionalContext", "")):
            fail(f"session gate must hand a message after a finished task to a fresh executor: {told!r}")
        refused(hook("tool", {"session_id": ended, "tool_name": "Bash", "tool_input": {"command": NEXT_STEP}}),
                delegate, "new pipeline entry after a finished task")
        refused(edit(repo / "file.txt", ended), delegate, "edit in the main clone after a finished task")
        stub, received = Path(work) / "bin", Path(work) / "executor.txt"
        stub.mkdir()
        (stub / "claude").write_text(f"#!/bin/sh\nprintf '%s\\n' \"$@\" > '{received}'\n", encoding="utf-8")
        (stub / "claude").chmod(0o755)
        task = Path(work) / "task.md"
        stubbed =probe_env(OFFLINE, PATH=f"{stub}{os.pathsep}{os.environ.get('PATH', '')}")

        def handed(body: str, *flags: str, session: str = ended) -> subprocess.CompletedProcess:
            task.write_text(body, encoding="utf-8")
            return run([sys.executable, str(repo / ".harness/kit/scripts/pipeline/pipeline-run.py"), "next", "change",
                        "--session", session, "--delegate", str(task), *flags], cwd=repo, env=stubbed)

        if not handed("probe task").returncode:
            fail("delegate must refuse a session whose permission mode needs a human")
        hook("prompt", {"session_id": ended, "prompt": "next task", "permission_mode": "auto"})
        if not handed("--rounds 5 probe task").returncode or handed("probe task").returncode:
            fail("delegate must refuse a task that starts with a flag and run a plain one")
        argv = received.read_text(encoding="utf-8").split("\n")
        if argv[:2] != ["-p", "--session-id"] or argv[3:5] != [inherited, ""] or argv[5:8] != ["probe task", "--permission-mode", "auto"] \
                or "--rounds" in "\n".join(argv):
            fail(f"fresh executor must get exactly the inherited conditions and the session permission mode: {argv!r}")
        if handed("answer", "--resume").returncode or received.read_text(encoding="utf-8").split("\n")[:4] != ["-p", "--resume", argv[2], "answer"]:
            fail("delegate --resume must continue the executor session with the human text only")

        # Вызов скилла без флагов условия наследует, вызов с флагами заменяет их целиком.
        replaced = call + " --base other-base --merge human"
        for prompt, expected in ((call + " next task", inherited), (replaced + " next task", replaced),
                                 ("next task", replaced)):
            hook("prompt", {"session_id": ended, "prompt": prompt, "permission_mode": "auto"})
            if handed("probe task").returncode or received.read_text(encoding="utf-8").split("\n")[3] != expected:
                fail(f"executor after {prompt!r} must get {expected!r}: {received.read_text(encoding='utf-8')!r}")

        # Codex узнает поток исполнителя из своего журнала, Cursor заводит чат заранее: передача и продолжение те же.
        for agent, binary, script, start, again in (
                ("codex", "codex", 'printf \'{"type":"thread.started","thread_id":"T1"}\\n\'',
                 ["exec", "--json", "--sandbox", "danger-full-access"], ["resume", "T1", "answer"]),
                ("cursor", "cursor-agent", '[ "$1" = create-chat ] && { echo C1; exit 0; }',
                 ["-p", "--force", "--trust", "--resume", "C1"], ["--resume", "C1", "answer"])):
            other = f"probe-ended-{agent}"
            hook("prompt", {"session_id": other, "prompt": inherited + " task"}, agent)
            hook("tool", {"session_id": other, "tool_name": "Bash", "tool_input": {"command": NEXT_STEP}}, agent)
            tool("pipeline-run.py", "next", "change", "--session", other)
            ended_file = session_file(repo, other)
            ended_file.write_text(json.dumps({**read_json(ended_file), "done": "probe"}), encoding="utf-8")
            (stub / binary).write_text(f"#!/bin/sh\n{script}\nprintf '%s\\n' \"$@\" > '{received}'\n", encoding="utf-8")
            (stub / binary).chmod(0o755)
            for reported in ("", "dontAsk"):
                if reported:
                    hook("prompt", {"session_id": other, "prompt": "next task", "permission_mode": reported}, agent)
                if handed("probe task", session=other).returncode == 0:
                    fail(f"{agent} delegate must refuse a session mode narrower than full access: {reported or '-'}")
            hook("prompt", {"session_id": other, "prompt": "next task", "permission_mode": "bypassPermissions"}, agent)
            for body, flags, expected in (("probe task", (), start), ("answer", ("--resume",), again)):
                done = handed(body, *flags, session=other)
                argv = received.read_text(encoding="utf-8").split("\n")
                tail = argv[argv.index(expected[0]):argv.index(expected[0]) + len(expected)] if expected[0] in argv else []
                called = ("$" + inherited[1:]) if agent == "codex" else inherited
                if done.returncode or tail != expected or flags == () and called not in argv:
                    fail(f"{agent} executor must start and continue like Claude Code: {done.stderr!r} {argv!r}")
            hook("prompt", {"session_id": other, "prompt": "answer"}, agent)
            if handed("answer", "--resume", session=other).returncode == 0:
                fail(f"{agent} delegate must forget full access once a message reports no permission mode")
            for prompt, expected in ((call + " next task", inherited), (replaced + " next task", replaced)):
                hook("prompt", {"session_id": other, "prompt": prompt, "permission_mode": "bypassPermissions"}, agent)
                done = handed("probe task", session=other)
                called = ("$" + expected[1:]) if agent == "codex" else expected
                if done.returncode or called not in received.read_text(encoding="utf-8").split("\n"):
                    fail(f"{agent} executor after {prompt!r} must get {called!r}: {done.stderr!r}")

        # Гейты идут фоновой командой: остановка ждет ее уведомления, фоновый сервер ее не держит.
        journal = Path(work) / "transcript.jsonl"
        stamp = datetime.now(timezone.utc).isoformat()

        def launch(use: str, command: str) -> str:
            call = {"type": "assistant", "message": {"content": [
                {"type": "tool_use", "id": use, "name": "Bash", "input": {"command": command}}]}}
            done = {"type": "user", "timestamp": stamp, "toolUseResult": {"backgroundTaskId": use},
                    "message": {"content": [{"type": "tool_result", "tool_use_id": use}]}}
            return json.dumps(call) + "\n" + json.dumps(done) + "\n"

        implement = instruction("steps/develop/implement/implement")
        stop = {"session_id": led, "transcript_path": str(journal)}
        journal.write_text(launch("toolu_server", "npm run dev"), encoding="utf-8")
        if not implement.fullmatch(hook("stop", stop)[0].get("reason", "")):
            fail("session gate must lead to the step while only a background server runs")
        with journal.open("a", encoding="utf-8") as handle:
            handle.write(launch("toolu_gates", NEXT_STEP + " --run gates"))
        allowed(hook("stop", stop), "stop while pipeline gates run in the background")
        notice = "<task-notification>\n<tool-use-id>toolu_gates</tool-use-id>\n<status>completed</status>"
        with journal.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps({"type": "user", "message": {"content": notice}}) + "\n")
        if not implement.fullmatch(hook("stop", stop)[0].get("reason", "")):
            fail("session gate must lead to the step once the background gates have finished")

        fault = registry(".harness/kit/messages.env", "gate_fault")
        engine = repo / ".harness" / "kit" / "scripts" / "pipeline_next.py"
        working = engine.read_text(encoding="utf-8")

        # Падает только оценка шага на остановке: успешная правка не возвращает уже показанную ошибку.
        engine.write_text(working + "\n\ndef on_stop(*_):\n    raise RuntimeError('probe-stop-fault')\n", encoding="utf-8")
        stopped, _ = hook("stop", {"session_id": led})
        if stopped.get("decision") != "block" or not fault.fullmatch(stopped.get("reason", "")):
            fail(f"session gate must report a failed stop evaluation: {stopped!r}")
        if edit(copy / "file.txt")[0]:
            fail("session gate must allow an edit the engine accepts while stop evaluation fails")
        repeated, _ = hook("stop", {"session_id": led})
        if repeated:
            fail(f"session gate must report the same engine error once: {repeated!r}")

        engine.write_text("raise RuntimeError('probe-fault')\n", encoding="utf-8")
        if "probe-fault" not in refused(edit(copy / "file.txt"), fault, "edit with a broken engine"):
            fail("session gate refusal does not name the engine error")
        allowed(edit(copy / "file.txt", free), "broken engine and a session outside the pipeline")
        told, _ = hook("prompt", {"session_id": led})
        if not fault.fullmatch(told.get("hookSpecificOutput", {}).get("additionalContext", "")):
            fail(f"session gate must report a broken engine on a prompt: {told!r}")
        # Cursor на сообщение человека текста не возвращает: показ ошибки остается за остановкой.
        if hook("prompt", {"conversation_id": led}, "cursor")[0] != {"continue": True}:
            fail("session gate must let a Cursor prompt through")
        followup, _ = hook("stop", {"conversation_id": led}, "cursor")
        if not fault.fullmatch(followup.get("followup_message", "")):
            fail(f"session gate must report a broken engine on a Cursor stop after a prompt: {followup!r}")
        if hook("stop", {"conversation_id": led}, "cursor")[0]:
            fail("session gate must report a broken engine on a Cursor stop once")


def check_hook_faults() -> None:
    """Сбой внутри проверки - объясненный отказ, а не трассировка с пропуском инструмента."""
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as work:
        repo = platform_copy(work)
        (repo / ".harness" / "kit" / "scripts" / "permission_policy.py").write_text(
            "raise KeyError('probe-fault')\n", encoding="utf-8")
        shell = json.dumps({"tool_name": "Bash", "tool_input": {"command": "git status"}})
        code, stdout, stderr = run_python(".harness/kit/hooks/agent-deny.py", shell, "claude", root=repo)
        refusal = json.loads(stdout).get("hookSpecificOutput", {}) if stdout else {}
        if code != 0 or refusal.get("permissionDecision") != "deny" \
                or "probe-fault" not in refusal.get("permissionDecisionReason", ""):
            fail(f"deny hook must refuse when its policy cannot be read: exit={code}, {stdout!r} {stderr!r}")

        tools = text_rules().forge.tools
        (repo / ".harness" / "kit" / "lib" / "authorship.py").write_text(
            "def signatures():\n    raise RuntimeError('probe-fault')\n\n\ndef signed(*_):\n    return True\n",
            encoding="utf-8")
        comment = json.dumps({"tool_name": tools.prefix + tools.comments[0], "tool_input": {"body": "Проба сбоя."}})
        code, stdout, stderr = run_python(SHARED_LINT, comment, root=repo)
        refusal = json.loads(stdout) if stdout else {}
        if code != 0 or refusal.get("deny") is not True \
                or not registry(".harness/kit/messages.env", "textlint_fault").fullmatch(refusal.get("reason", "")):
            fail(f"forge text hook must refuse when its check fails: exit={code}, {stdout!r} {stderr!r}")


class Proxy:
    """Модуль загрузчика с подмененными атрибутами: ветки Windows проверяются на любой машине."""

    def __init__(self, real, **changed):
        self.real, self.changed = real, changed

    def __getattr__(self, name: str):
        return self.changed[name] if name in self.changed else getattr(self.real, name)


def load_loader(root: Path):
    """Загрузчик и вход хуков над пробным корнем: вход берет загрузчик пробы, а не корня проекта."""
    ah = load_file("harness_loader_probe", ROOT / ".harness" / "ah.py")
    entry = load_file("harness_dispatch_probe", ROOT / DISPATCH)
    ah.ROOT, ah.CACHE = root, root / "cache"
    entry.ROOT, entry.HOOKS, entry.loader = root, root / ".harness" / "kit" / "hooks", lambda: ah
    (root / ".harness" / "kit" / "hooks").mkdir(parents=True, exist_ok=True)
    (root / ".harness" / "kit" / "hooks" / "probe.py").write_text("", encoding="utf-8")
    (root / ".harness" / "project").mkdir(parents=True, exist_ok=True)
    return ah, entry


# Вызов pipeline-run.py вводит сессию в конвейер: загрузчик ставит слой и передает хук.
PIPED = {"session_id": "probe-piped", "tool_name": "Bash", "tool_input": {"command": NEXT_STEP}}


def loader_call(module, *args: str, payload: dict | None = None) -> tuple[object, str, str]:
    out, err, given = io.StringIO(), io.StringIO(), sys.stdin
    sys.stdin = io.TextIOWrapper(io.BytesIO(json.dumps(PIPED if payload is None else payload).encode("utf-8")),
                                 encoding="utf-8")
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            code = module.main(list(args))
        except SystemExit as stop:
            code = stop.code
        finally:
            sys.stdin = given
    return code, out.getvalue(), err.getvalue()


def expect_refusal(ah, entry, reason: str, where: str, *fetch: str) -> None:
    """Отказ хука: Cursor получает JSON deny с причиной, Claude Code - текст и код 2, команда - строку без трассировки."""
    code, stdout, _ = loader_call(entry, *fetch, "probe", "cursor", "tool")
    answer = json.loads(stdout) if stdout.startswith("{") else {}
    if code != 0 or answer.get("permission") != "deny" or reason not in answer.get("user_message", ""):
        fail(f"loader must refuse Cursor with JSON on {where}: {code!r} {stdout!r}")
    code, stdout, stderr = loader_call(entry, *fetch, "probe", "claude")
    if code != 2 or stdout or reason not in stderr or "Traceback" in stderr:
        fail(f"loader must refuse Claude Code with text on {where}: {code!r} {stdout!r} {stderr!r}")
    code, _, _ = loader_call(ah, "install")
    if not isinstance(code, str) or reason not in code:
        fail(f"loader command must stop with the reason on {where}: {code!r}")


def kit_home(module, root: Path) -> str:
    """Версия в кеше с верным отпечатком: загрузчик берет ее без сети."""
    (root / "kit" / "installer").mkdir(parents=True, exist_ok=True)
    (root / "kit" / module.ENTRY).write_text("", encoding="utf-8")
    tree = module.tree_digest([(module.ENTRY, b"")])
    lock = {"kit": {"name": "agent-harness", "version": "0", "tree": tree}}
    shutil.copytree(root / "kit", module.home_of(lock["kit"]), dirs_exist_ok=True)
    (root / ".harness" / "project" / "lock.json").write_text(json.dumps(lock), encoding="utf-8")
    return tree


def check_loader() -> None:
    """Загрузчик: нечитаемый lock и недоступный выпуск - отказ с причиной; ссылку на сборку junction меняет
    под замком, а несозданный junction - отказ; без фильтра tarfile архив не распаковывается."""
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as work:
        root = Path(work).resolve()
        ah, entry = load_loader(root)
        lock = root / ".harness" / "project" / "lock.json"
        for raw, key in ((b"\xef\xbb\xbf{}", "lock_bom"), (b"{", "lock_broken"), (b'{"kit": 1}', "lock_kit"),
                         (b"[]", "lock_kit")):
            lock.write_bytes(raw)
            expect_refusal(ah, entry, ah.MSG_lock_bom if key == "lock_bom" else ah.MSG_lock_kit if key == "lock_kit"
                           else ".harness/project/lock.json - не JSON", key)
        lock.write_text(json.dumps({"kit": {"name": "agent-harness"}}), encoding="utf-8")
        if entry.ready("probe", False) != entry.HOOKS / "probe.py":
            fail("loader must run a hook on the placed layer when lock has no kit.tree")

        lock.write_text(json.dumps({"kit": {"name": "agent-harness", "version": "0", "tree": "0" * 64,
                                            "repository": (root / "missing").as_uri()}}), encoding="utf-8")
        expect_refusal(ah, entry, ah.MSG_download.split("%s")[0], "missing release", "--fetch")
        tree = kit_home(ah, root)
        record = {"kit": tree}
        (root / "repo" / "harness").mkdir(parents=True)
        (root / "repo" / "harness" / "installed.json").write_text(json.dumps(record), encoding="utf-8")
        (root / ".git").write_text(f"gitdir: {root / 'repo'}\n", encoding="utf-8")
        if entry.placed_tree() != tree:
            fail("loader must find the installed record through a .git file without git")
        (root / ".git").unlink()
        (root / "repo").rename(root / ".git")
        if entry.placed_tree() != tree or entry.ready("probe", False) != entry.HOOKS / "probe.py":
            fail("hook fast path must read the installed record without git")
        shutil.rmtree(root / ".git")

        def no_junction(command, *args, **kwargs):
            return subprocess.CompletedProcess(command, 1, "", "probe-access-denied")

        home = ah.home_of({"name": "agent-harness", "version": "0"})
        ah.subprocess, ah.os = Proxy(subprocess, run=no_junction), Proxy(os, name="nt")
        try:
            ah.linked(root / "unlinked", home)
            fail("loader must refuse a junction it could not create")
        except SystemExit as stop:
            if "probe-access-denied" not in str(stop.code):
                fail(f"loader must name the junction failure: {stop.code!r}")

        link, old = root / "linked", root / "old"
        old.mkdir()
        link.symlink_to(old, target_is_directory=True)

        def mklink(command, *args, **kwargs):
            time.sleep(0.02)
            target = Path(command[4])
            if os.path.lexists(target):
                return subprocess.CompletedProcess(command, 1, "", "exists")
            target.symlink_to(command[5], target_is_directory=True)
            return subprocess.CompletedProcess(command, 0, "", "")

        ah.subprocess = Proxy(subprocess, run=mklink)
        faults: list[object] = []

        def relink() -> None:
            try:
                ah.linked(link, home)
            except (SystemExit, Exception) as error:
                faults.append(error)

        threads = [threading.Thread(target=relink) for _ in range(8)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        if faults or os.path.realpath(link) != os.path.realpath(home) or (home.parent / ".link.lock").exists():
            fail(f"parallel loaders must replace the Windows junction one at a time: {faults!r}")

        archive = root / "kit.tar.gz"
        with tarfile.open(archive, "w:gz") as tar:
            tar.add(root / "kit", arcname="kit")
        ah.subprocess, ah.os = subprocess, os
        if not (ah.unpacked(archive, root / "unpacked", tree) / ah.ENTRY).is_file():
            fail("loader must unpack an archive with the data filter")
        guard = tarfile.data_filter
        del tarfile.data_filter
        try:
            ah.unpacked(archive, root / "refused", tree)
            fail("loader must refuse to unpack without the tarfile data filter")
        except SystemExit as stop:
            if "3.11.4" not in str(stop.code) or (root / "refused").exists():
                fail(f"loader must name the Python version it needs: {stop.code!r}")
        finally:
            tarfile.data_filter = guard


def check_pipeline_modes() -> None:
    """Сессия вне конвейера без слоя и сети получает пустой ответ, сессия конвейера - установку и отказ с
    причиной, чтение settings.env закрыто в обоих режимах у Claude Code, Codex и Cursor."""
    ran = os.environ.pop(AGENT_RUN[0], None)
    try:
        pipeline_modes()
    finally:
        if ran is not None:
            os.environ[AGENT_RUN[0]] = ran


def pipeline_modes() -> None:
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as work:
        root = Path(work).resolve()
        ah, entry = load_loader(root)
        (root / ".git").mkdir()
        (root / ".harness" / "kit" / "methodology.json").write_text(json.dumps(
            {"entries": {"ah-issue-dev": {"kind": "skill", "default": True, "pipeline": "change", "workspace": "task",
                                          "flags": {}}}}), encoding="utf-8")
        lock = root / ".harness" / "project" / "lock.json"
        lock.write_text(json.dumps({"kit": {"name": "agent-harness", "tree": "0" * 64,
                                            "repository": (root / "missing").as_uri()}}), encoding="utf-8")
        led = "probe-led"
        entry.session_file(root, led).parent.mkdir(parents=True)
        entry.session_file(root, led).write_text("{}", encoding="utf-8")
        secret = root / ".harness" / "settings.env"
        for agent in ("claude", "codex", "cursor"):
            key = "conversation_id" if agent == "cursor" else "session_id"

            def call(event: str, payload: dict, *fetch: str) -> tuple[object, str, str]:
                return loader_call(entry, *fetch, "agent-gate", agent, event, payload=payload)

            def neutral(result: tuple[object, str, str], case: str) -> None:
                if result != (0, "", ""):
                    fail(f"{agent}: loader must answer nothing outside the pipeline: {case}: {result!r}")

            def denied(result: tuple[object, str, str], reason: str, case: str) -> None:
                code, stdout, stderr = result
                answer = json.loads(stdout) if stdout.startswith("{") else {}
                said = answer.get("user_message", "") if agent == "cursor" else stderr
                blocked = answer.get("permission") == "deny" or answer.get("continue") is False \
                    if agent == "cursor" else code == 2 and not stdout
                if not blocked or reason not in said or "allow" in stdout:
                    fail(f"{agent}: loader must refuse {case}: {result!r}")

            free = {key: "probe-free", "tool_name": "Bash", "tool_input": {"command": "git status"}}
            neutral(call("tool", free), "a tool call")
            neutral(call("prompt", {key: "probe-free", "prompt": "fix the build"}, "--fetch"), "a prompt")
            neutral(call("stop", {key: "probe-free"}), "a stop")
            neutral(call("tool", {key: "probe-free", "tool_name": "Edit", "tool_input": {"file_path": str(secret)}}),
                    "an edit of settings.env")
            if (root / ".harness" / "kit").is_symlink() or ah.CACHE.exists():
                fail(f"{agent}: loader must not place the layer outside the pipeline")

            refusal = entry.MSG_hook_refused.split(":")[0]
            denied(call("prompt", {key: "probe-entry", "prompt": "/ah-issue-dev task"}, "--fetch"), refusal,
                   "an entry prompt when the layer cannot be placed")
            denied(call("tool", {**free, key: led}), refusal, "a pipeline session when the layer cannot be placed")
            denied(call("tool", {**free, key: "probe-run", "tool_input": {"command": NEXT_STEP}}), refusal,
                   "a pipeline-run.py call when the layer cannot be placed")

            reads = [{"tool_name": "Read", "tool_input": {"file_path": str(secret)}},
                     {"tool_name": "Bash", "tool_input": {"command": "cat .harness/settings.env"}}]
            for session in ("probe-free", led):
                for payload in reads:
                    denied(call("tool", {key: session, **payload}), entry.MSG_settings_read, f"{payload} in {session}")
                if agent == "cursor":
                    denied(call("read", {key: session, "file_path": str(secret)}), entry.MSG_settings_read,
                           f"beforeReadFile of settings.env in {session}")
            if agent == "cursor":
                neutral(call("read", {key: "probe-free", "file_path": str(root / "README.md")}), "beforeReadFile")
            os.environ[entry.AGENT_RUN] = "1"
            try:
                denied(call("tool", free), refusal, "an agent-run.py session when the layer cannot be placed")
            finally:
                del os.environ[entry.AGENT_RUN]

            code, stdout, stderr = loader_call(entry, "--fetch", "session-start", agent)
            shown = json.loads(stdout).get("systemMessage", "") if agent == "claude" and stdout else stderr
            if code != 0 or entry.MSG_start_unplaced.split(":")[0] not in shown or agent != "claude" and stdout:
                fail(f"{agent}: session start must warn and go on when the layer cannot be placed: {code!r} {stdout!r} {stderr!r}")

        lock.write_text(json.dumps({"kit": {"name": "agent-harness"}}), encoding="utf-8")
        (root / ".harness" / "kit" / "hooks" / "probe.py").write_text(
            "import sys\nprint(sys.stdin.read())\n", encoding="utf-8")
        code, stdout, _ = loader_call(entry, "probe", "claude", payload={"session_id": led, "probe": "passed"})
        if code != 0 or json.loads(stdout).get("probe") != "passed":
            fail(f"loader must run the hook of a pipeline session with its input: {code!r} {stdout!r}")


def check_session_start() -> None:
    """Подготовка удаленной сессии: успех отдает одну строку, отказ шага - вывод этого шага, а не всех."""
    bash = find_shell()
    if not bash or not shutil.which("git"):
        print("SKIP session start output: bash or git is unavailable")
        return
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as work:
        project = Path(work).resolve() / "project"
        scripts = project / ".harness" / "kit" / "utils" / "provisioning" / "scripts"
        scripts.mkdir(parents=True)
        if run(["git", "init", "-q", str(project)], env=probe_env()).returncode != 0:
            fail("session start probe repository was not created")
        # Хук находит корень по своему слою: слой пробы берет хуки, библиотеку и реестр установленного дерева.
        for part in ("hooks", "lib", "messages.env"):
            (project / ".harness" / "kit" / part).symlink_to(ROOT / ".harness" / "kit" / part)

        def stub(name: str, code: int = 0, steps: int = 0) -> None:
            # Шаги проекта хук зовет тем же ensure-repo-deps.sh с флагом --only-steps.
            only = f'case "$*" in *--only-steps*) echo probe-noise-project-step; exit {steps} ;; esac\n'
            (scripts / name).write_text(f"#!/bin/bash\n{only}echo probe-noise-{name}\nexit {code}\n",
                                        encoding="utf-8", newline="\n")
            (scripts / name).chmod(0o755)

        def start() -> subprocess.CompletedProcess:
            environment = probe_env(AGENT_REMOTE="true", AGENT_ENV_FILE="")
            return run([bash, (project / SESSION_START).as_posix()], cwd=project, env=environment)

        for name in SESSION_STUBS:
            stub(name)
        quiet = start()
        journal = project / ".git" / "harness" / "session-start.log"
        if quiet.returncode != 0 or quiet.stderr.strip() or len(quiet.stdout.strip().splitlines()) != 1 \
                or "probe-noise" in quiet.stdout:
            fail(f"session start must report success with one line: {quiet.stdout!r} {quiet.stderr!r}")
        if not journal.is_file() or "probe-noise-ensure-repo-deps.sh" not in journal.read_text(encoding="utf-8"):
            fail("session start did not keep step output in its journal")

        stub("ensure-lsp.sh", 1)
        soft = start()
        if soft.returncode != 0 or "probe-noise-ensure-lsp.sh" not in soft.stdout \
                or "probe-noise-ensure-repo-deps.sh" in soft.stdout:
            fail(f"session start must show the output of the failed optional step only: {soft.stdout!r}")

        stub("ensure-lsp.sh")
        stub("ensure-repo-deps.sh", steps=1)
        step = start()
        ready = registry(".harness/kit/messages.env", "session_ready")
        if step.returncode != 0 or "probe-noise-project-step" not in step.stdout or ready.search(step.stdout):
            fail(f"session start must show a failed project step and must not report readiness: {step.stdout!r}")

        stub("ensure-repo-deps.sh", 1)
        hard = start()
        if hard.returncode == 0 or "probe-noise-ensure-repo-deps.sh" not in hard.stderr or "probe-noise" in hard.stdout:
            fail(f"session start must fail with the output of the failed required step: {hard.stdout!r} {hard.stderr!r}")


def check_session_env() -> None:
    """Окружение сессии: расширение проекта доходит до экспорта и до запущенной команды, его отказ назван."""
    bash = find_shell()
    if not bash:
        print("SKIP session environment: bash is unavailable")
        return
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as work:
        repo = platform_copy(work)
        manifest = repo / ".harness" / "project" / "manifest.json"
        project = read_json(manifest)
        project["modules"]["agents"].setdefault("settings", {})["envScript"] = "probe-env.sh"
        manifest.write_text(json.dumps(project, ensure_ascii=False), encoding="utf-8")
        script = (repo / SESSION_ENV).as_posix()

        def extension(code: int) -> None:
            (repo / "probe-env.sh").write_text(f"echo 'export HARNESS_PROBE_ENV=1'\nexit {code}\n",
                                               encoding="utf-8", newline="\n")

        extension(0)
        shown = run([bash, script, "--export"], cwd=repo, env=probe_env())
        if shown.returncode != 0 or "export PATH=" not in shown.stdout or "HARNESS_PROBE_ENV=1" not in shown.stdout:
            fail(f"session-env.sh --export must print the toolchain and the project extension: {shown.stdout!r} {shown.stderr!r}")

        extension(1)
        broken = run([bash, script, "--export"], cwd=repo, env=probe_env())
        named = registry(".harness/kit/utils/provisioning/messages.env", "session_env_extension_failed")
        if broken.returncode != 1 or "export PATH=" not in broken.stdout or "HARNESS_PROBE_ENV" in broken.stdout \
                or not named.search(broken.stderr):
            fail(f"session-env.sh --export must name a failed extension and keep the toolchain: {broken.stdout!r} {broken.stderr!r}")


def check_shell_adapters() -> None:
    bash = find_shell()
    if not bash:
        print("SKIP shell adapter syntax: bash is unavailable")
        return
    for path in SHELL_HOOKS:
        if not (ROOT / path).exists():
            continue
        result = run([bash, "-n", path], cwd=ROOT)
        if result.returncode != 0:
            fail(f"{path} has invalid shell syntax: {result.stderr.strip()}")

    if (ROOT / ".claude").is_dir():
        environment = os.environ.copy()
        environment["CLAUDE_CODE_REMOTE"] = "false"
        session = run([bash, ".harness/hooks/python.cmd", DISPATCH, "session-start", "claude"], cwd=ROOT, env=environment)
        if session.returncode != 0:
            fail(f"Claude session adapter failed its local no-op: {session.stderr.strip()}")
        skill_bridge = ROOT / ".claude" / "skills"
        if not skill_bridge.is_dir() or skill_bridge.resolve() != (ROOT / ".agents" / "skills").resolve():
            fail("Claude session adapter did not bridge .claude/skills to canonical .agents/skills")

    # Хук стека ставит модуль стека: в дереве без него проверять нечего.
    for path in (path for path in FILE_GATE_HOOKS if (ROOT / path).exists()):
        hook = run([bash, path], cwd=ROOT, input="{}")
        if hook.returncode != 0:
            fail(f"{path} failed its no-file no-op: {hook.stderr.strip()}")


def check_powershell_hook() -> None:
    powershell = shutil.which("pwsh")
    if not (ROOT / ".harness" / "kit" / "hooks" / "code-cleanup.ps1").exists():
        return
    if not powershell:
        print("SKIP PowerShell hook syntax: PowerShell is unavailable")
        return
    script = str(ROOT / ".harness" / "kit" / "hooks" / "code-cleanup.ps1").replace("'", "''")
    command = f"$errors=$null; [void][System.Management.Automation.Language.Parser]::ParseFile('{script}', [ref]$null, [ref]$errors); if ($errors) {{ exit 1 }}"
    result = run([powershell, "-NoProfile", "-Command", command])
    if result.returncode != 0:
        fail(f"code-cleanup.ps1 has invalid PowerShell syntax: {result.stderr.strip()}")


def main() -> int:
    try:
        check_configs()
        check_text_lint()
        check_findings_gate()
        check_close_gate()
        check_merge_gate()
        check_pipeline_deny()
        check_release_merge()
        check_base_red()
        check_queued_check()
        check_rewritten_base()
        check_marker_gate()
        check_agent_branches()
        check_session_gate()
        check_hook_faults()
        check_loader()
        check_pipeline_modes()
        check_session_start()
        check_session_env()
        check_shell_adapters()
        check_powershell_hook()
    except (AssertionError, OSError, ValueError, json.JSONDecodeError) as error:
        print(f"hooks: FAIL: {error}", file=sys.stderr)
        return 1
    print("hooks: shared logic, agent dialects and manifests passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
