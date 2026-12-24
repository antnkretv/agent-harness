#!/usr/bin/env python3
from __future__ import annotations

import contextlib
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


SHARED_LINT = ".harness/kit/hooks/forge-text-lint.py"
GATE = ".harness/kit/hooks/agent-gate.py"
DISPATCH = ".harness/hooks/dispatch.py"
NEXT_STEP = "./.harness/hooks/python.cmd .harness/kit/scripts/pipeline/pipeline-run.py next change"
AGENT_RUN = ("HARNESS_AGENT_RUN",)
# Поставщик пробы без репозитория, токена и входа gh: адаптер отказывает до сети, task-worktree.py идет дальше
# без сверки запросов.
OFFLINE = AGENT_RUN + ("GH_TOKEN", "GITLAB_TOKEN", "CI_PROJECT_PATH", "GITHUB_REPOSITORY", "GITHUB_API_URL", "GITHUB_SERVER_URL")
# Git-хук экспортирует адрес своего репозитория: с ним команды пробы ушли бы в настоящее дерево.
GIT_LOCATION = ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR")


def fail(message: str) -> None:
    raise AssertionError(message)


def read_json(path: Path) -> dict:
    with path.open(encoding="utf-8") as stream:
        return json.load(stream)


def run(argv: list[str], **kwargs) -> subprocess.CompletedProcess:
    """Общий запуск: кодировка и политика ошибок одни на все проверки."""
    return subprocess.run(argv, capture_output=True, text=True, encoding="utf-8",
                          errors="replace", check=False, **kwargs)


def probe_env(drop: tuple[str, ...] = (), **extra: str) -> dict[str, str]:
    unsigned = {"GH_CONFIG_DIR": os.devnull} if "GH_TOKEN" in drop else {}
    return {**{name: value for name, value in os.environ.items() if name not in GIT_LOCATION + drop}, **unsigned, **extra}


def run_python(path: str, payload: str, *args: str, root: Path = ROOT,
               drop: tuple[str, ...] = ()) -> tuple[int, str, str]:
    environment = probe_env(drop, PYTHONIOENCODING="utf-8")
    result = run([sys.executable, str(root / path), *args], cwd=root, env=environment, input=payload)
    return result.returncode, result.stdout.strip(), result.stderr.strip()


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
        "./.harness/hooks/python.cmd .harness/kit/lib/forge.py close-change 5 --body note.md",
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
            release = pipeline_next.MainSession(ROOT, {"entry": entry, "acks": {}})
            release.__dict__.update(pull=pull)
            found = release.walk(release.steps[1:3]).id
            if found != expected:
                fail(f"release PR with --merge {merge or '-'} and Check {state} must lead to {expected}, got {found}")
    finally:
        facts_release.head_checks, forge.change_link, forge.change_ref = saved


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
    from ci_common import CUT_PREFIX, HOTFIX_PREFIX, RELEASES, module_paths

    release, base = merge_policy.release_branches()
    task, cut = "squash", "merge"
    pulls = {"1": ("feature/probe", base), "2": ("fix/probe", release), "3": (base, release)}
    wanted = {"1": task, "2": task, "3": task}
    if RELEASES in module_paths():
        branch, hotfix = CUT_PREFIX + "9.9.9", HOTFIX_PREFIX + "9.9.10"
        pulls.update({"3": (branch, release), "4": (hotfix, release), "5": (merge_policy.BACK_PREFIX + "v9.9.9", base),
                      "6": (branch, base), "7": (hotfix, base), "8": ("fix/probe", branch), "9": ("fix/probe", hotfix),
                      "10": (HOTFIX_PREFIX + "123-payment-timeout", release)})
        wanted.update({"3": cut, "4": cut, "5": cut, "6": cut, "7": cut, "8": task, "9": task, "10": task})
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


def check_push_gate() -> None:
    """Принудительный push: force-with-lease в ветку задачи проходит, в базовую и выпускную ветки манифеста и голый
    --force - отказ."""
    sys.path.insert(0, str(ROOT / ".harness" / "kit" / "scripts"))
    import script_paths  # noqa: F401
    import merge_policy

    release, base = merge_policy.release_branches()
    lease = "git push --force-with-lease"
    allowed = [f"{lease} origin feat/42-probe", f"{lease} --force-if-includes origin HEAD:feat/42-probe",
               f"git -C . push --force-with-lease=feat/42-probe:abc origin +feat/42-probe"]
    protected = [f"{lease} origin {branch}" for branch in (base, release)]
    protected += [f"{lease} origin HEAD:{base}", f"{lease} --force-if-includes origin HEAD:refs/heads/{release}",
                  f"{lease} origin +{base}", f"git status && {lease} origin {release}"]
    forced = ["git push --force origin feat/42-probe", "git push -f origin feat/42-probe", "git push origin +feat/42-probe"]
    refusals = {"perms_push_protected": protected, "perms_push_force": forced}
    for command in allowed:
        found = merge_policy.refusal("bash", {"command": command}, ROOT, True)
        if found:
            fail(f"push gate must allow {command}: {found}")
    for key, commands in refusals.items():
        for command in commands:
            if not registry(".harness/kit/messages.env", key).fullmatch(merge_policy.refusal("bash", {"command": command}, ROOT, True)):
                fail(f"push gate must refuse {command} with {key}")
    environment = probe_env(AGENT_RUN, PYTHONIOENCODING="utf-8")
    for agent in ("claude", "codex", "cursor"):
        key = "conversation_id" if agent == "cursor" else "session_id"
        for command, denied in ((protected[0], True), (allowed[0], False)):
            given = json.dumps({key: "probe-outside", "tool_name": "Bash", "tool_input": {"command": command}})
            done = run([sys.executable, str(ROOT / DISPATCH), "agent-deny", agent], cwd=ROOT, env=environment, input=given)
            if (done.returncode == 2 or '"deny"' in done.stdout) != denied:
                fail(f"{agent}: agent-deny outside the pipeline must {'refuse' if denied else 'allow'} {command!r}: "
                     f"{done.returncode} {done.stdout!r}")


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
    expect_silent(SHARED_LINT, payload("- Исправление в ветку релиза отдельным PR"))
    for deferred in ("Опечатку починю отдельным PR позже.", "Опечатку починю отдельным PR в ветку develop.",
                     "Опечатку починю отдельным PR в release/1.2.0 потом."):
        if expect_json(SHARED_LINT, payload(deferred)).get("deny") is not True:
            fail(f"shared forge text hook passed a deferral to a separate PR: {deferred}")
    expect_silent(SHARED_LINT, payload(f"> беру {phrase}\n\nНет, чиню здесь же."))
    # Тело задачи - место, где отложенное живет по праву.
    expect_silent(SHARED_LINT, payload(announced, tools.prefix + tools.documents[0]))

    opened = tools.prefix + (tools.opens or ("open_change",))[0]
    report = f"## Самопроверка\n\n- 11. Второй источник истины: находка: общий хелпер беру {phrase}.\n\n## Что сделано\n\nПравка."
    expect_silent(SHARED_LINT, payload(report, opened, template="change/description"))
    if expect_json(SHARED_LINT, payload(report + f"\n\n{announced}", opened, template="change/description")).get("deny") is not True:
        fail("shared forge text hook passed a deferral of the agent outside the report sections")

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
    named = text + "\n\n---\nМодель: **model-one**\nСессия: **s**"
    expect_silent(SHARED_LINT, payload(named.replace("Модель: **model-one**\n", "") + "\n\n" + text_data.mark(
        "comment/note", {"Digest": text_data.digest(named)})))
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
                 "from task_workspace import Workspace; print(Workspace('.').record(sys.argv[1]))")
        record = Path(run([sys.executable, "-c", probe, branch], cwd=repo, env=probe_env()).stdout.strip())
        record.parent.mkdir(parents=True, exist_ok=True)
        record.write_text(json.dumps({"branch": branch, "base": "origin/develop", "change": 0, "phase": "active",
                                     "paths": {"tree": os.path.relpath(repo, record.parent)}}), encoding="utf-8")
        committed, pushed, text = check(branch)
        if committed.returncode != 0 or f"Task-Branch: {branch}" not in text:
            fail(f"commit-msg must mark Task-Branch in a held task copy: {committed.stderr.strip()}")
        if pushed.returncode == 0:
            fail("pre-push must refuse a foreign branch from a held task copy")


def task_repo(work: str) -> Path:
    repo = platform_copy(work)
    manifest = read_json(repo / ".harness" / "project" / "manifest.json")
    modules = manifest.setdefault("modules", {})
    for holder in manifest.get("git", {}).get("extensions", {}).values():
        settings = holder.get("settings", {})
        settings.update({key: "" for key in ("repo", "project") if key in settings})
    modules.pop("tracker", None)
    (repo / ".harness" / "project" / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")
    base = manifest.get("git", {}).get("settings", {}).get("baseBranch", "main")
    origin = Path(work) / "origin.git"
    (repo / "file.txt").write_text("probe\n", encoding="utf-8")
    (repo / ".gitignore").write_text("/.harness/\n", encoding="utf-8")
    for command in (["init", "-q", "--bare", str(origin)], ["init", "-q", "-b", base], ["add", "file.txt", ".gitignore"],
                    ["-c", "user.name=probe", "-c", "user.email=probe@example.invalid", "-c", "core.hooksPath=",
                     "commit", "-q", "-m", "chore: probe"], ["remote", "add", "origin", str(origin)],
                    ["-c", "core.hooksPath=", "push", "-q", "origin", base]):
        done = run(["git", *command], cwd=repo, env=probe_env())
        if done.returncode != 0:
            fail(f"session gate probe repository: git {command[0]} failed: {done.stderr.strip()}")
    return repo


def pipeline_tool(repo: Path, name: str, *args: str, cwd: Path | None = None) -> str:
    done = run([sys.executable, str(repo / ".harness/kit/scripts/pipeline" / name), *args], cwd=cwd or repo,
               env=probe_env(OFFLINE, PYTHONIOENCODING="utf-8"))
    if done.returncode != 0:
        fail(f"probe: {name} {' '.join(args)} failed: {done.stderr.strip() or done.stdout.strip()}")
    return done.stdout.strip()


def check_base_fork() -> None:
    """База без harness: ветка задачи идет от головы основного клона, где harness закоммичен, а свои коммиты
    задачи считаются от этой головы."""
    if not shutil.which("git"):
        print("SKIP base fork: git is unavailable")
        return
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as work:
        repo = task_repo(work)
        for command in (["switch", "-q", "-c", "feature/kit"], ["add", "-f", ".harness/project/lock.json"],
                        ["-c", "user.name=probe", "-c", "user.email=probe@example.invalid", "-c", "core.hooksPath=",
                         "commit", "-q", "-m", "chore: установка комплекта"]):
            run(["git", *command], cwd=repo, env=probe_env())
        head = run(["git", "rev-parse", "HEAD"], cwd=repo, env=probe_env()).stdout.strip()
        done = run([sys.executable, str(repo / ".harness/kit/scripts/pipeline/task-worktree.py"), "start", "--type", "chore",
                    "--key", "probe-fork", "--json"], cwd=repo, env=probe_env(OFFLINE + ("CI",), PYTHONIOENCODING="utf-8"))
        data = json.loads(done.stdout or "{}")
        if done.returncode or (data.get("allocationHead"), data.get("fork")) != (head, head) or head[:12] not in done.stderr:
            fail(f"start over a base without harness must fork from the harnessed head: {done.stdout} {done.stderr}")


def check_task_folder() -> None:
    if not shutil.which("git"):
        print("SKIP task folder: git is unavailable")
        return
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as work:
        repo = task_repo(work)

        def started(key: str) -> dict:
            return json.loads(pipeline_tool(repo, "task-worktree.py", "start", "--type", "chore", "--key", key, "--worktree", "--json"))

        def git(*args: str, cwd: Path = repo) -> subprocess.CompletedProcess:
            return run(["git", *args], cwd=cwd, env=probe_env())

        taken = started("probe-take")
        folder = repo / ".harness" / "worktrees" / taken["branch"]
        tree = Path(taken["path"])
        (tree / "draft.txt").write_text("probe\n", encoding="utf-8")
        code, _, stderr = run_python(".harness/kit/scripts/pipeline/task-worktree.py", "", "take", taken["branch"],
                                     root=repo, drop=OFFLINE)
        if code == 0 or not (tree / ".git").is_file():
            fail(f"take must refuse a tree with uncommitted files: {code} {stderr!r}")
        (tree / "draft.txt").unlink()
        current = git("branch", "--show-current").stdout.strip()
        pipeline_tool(repo, "task-worktree.py", "take", taken["branch"])
        if (git("branch", "--show-current").stdout.strip() != current or not (tree / ".git").is_file()
                or git("branch", "--show-current", cwd=tree).stdout.strip()
                or "[" + taken["branch"] + "]" in git("worktree", "list").stdout):
            fail("take must only release the task branch: keep the main clone and the tree, detach the tree")
        probe = ("import sys, types; sys.path.insert(0, '.harness/kit/scripts'); import script_paths; "
                 "from ci_common import msg; from task_workspace import Workspace\n"
                 "try: Workspace('.').cleanup(sys.argv[1], observed=types.SimpleNamespace(state='open', merge_sha='', number=1))\n"
                 "except RuntimeError as error: print(str(error) == msg('workspace_merge_required', sys.argv[1]))")
        refused = run([sys.executable, "-c", probe, taken["branch"]], cwd=repo, env=probe_env(OFFLINE))
        if refused.stdout.strip() != "True" or not (tree / ".git").is_file():
            fail(f"cleanup before merge must refuse as unmerged and keep the tree: {refused.stdout!r} {refused.stderr!r}")
        git("switch", "-q", taken["branch"])
        handed = pipeline_tool(repo, "task-worktree.py", "handoff")
        if handed.splitlines()[:1] != [f"branch={taken['branch']}"]:
            fail(f"handoff must print the task branch first: {handed!r}")
        if (repo / ".harness" / "worktrees" / ".locks").exists() or not all(
                (folder / f"{name}.lock").is_file() for name in ("pipeline", "task")):
            fail("task locks must live in the task folder, not in .harness/worktrees/.locks")
        record = read_json(folder / "task.json")
        if Path(os.path.normpath(folder / record["paths"]["tree"])) != repo.resolve():
            fail(f"handoff after take must make the main clone the task copy: {record!r}")
        git("switch", "-q", "--detach")
        copy = Path(work) / "copy"
        git("worktree", "add", "-q", str(copy), taken["branch"])
        shutil.copytree(repo / ".harness", copy / ".harness", ignore=shutil.ignore_patterns("worktrees", "session"))
        pipeline_tool(copy, "task-worktree.py", "handoff", cwd=copy)
        if git("config", "--worktree", "--get", "core.hooksPath").stdout.strip():
            fail("handoff to another copy must return the shared hooks to the previous copy")
        if not git("-c", "user.name=probe", "-c", "user.email=probe@example.invalid", "commit", "-q", "--allow-empty",
                   "-m", "probe", cwd=copy).returncode:
            fail("after handoff the task commit-msg hook must refuse a commit without the task key")
        pipeline_tool(copy, "task-worktree.py", "take", taken["branch"], cwd=copy)
        if git("config", "--worktree", "--get", "core.hooksPath", cwd=copy).stdout.strip():
            fail("take must return the shared hooks to the released copy")

        gone = started("probe-gone")
        shutil.rmtree(gone["path"])
        pipeline_tool(repo, "task-worktree.py", "take", gone["branch"])
        if git("switch", "-q", gone["branch"]).returncode:
            fail("take after the tree is removed must release the task branch for the main clone")
        git("switch", "-q", "--detach")

        broken = started("probe-broken")
        folder = repo / ".harness" / "worktrees" / broken["branch"]
        pipeline_tool(repo, "task-worktree.py", "take", broken["branch"])
        (Path(broken["path"]) / ".git").unlink()
        git("update-ref", "-d", "refs/heads/" + broken["branch"])
        pipeline_tool(repo, "task-worktree.py", "cleanup")
        if folder.exists():
            fail("cleanup must remove a broken task folder")

        heard = repo / ".harness" / "worktrees" / ".entry.json"
        heard.write_text(json.dumps({"merge": "agent"}), encoding="utf-8")
        chosen = started("probe-heard")
        plain = json.loads(pipeline_tool(repo, "task-worktree.py", "start", "--type", "chore", "--key", "probe-plain", "--json"))
        terms = [read_json(repo / ".harness" / "worktrees" / data["branch"] / "task.json")["terms"] for data in (taken, chosen, plain)]
        if ([(found["worktree"], found["merge"]) for found in terms] != [("true", "human"), ("false", "agent"), ("false", "human")]
                or heard.exists()):
            fail(f"task terms come from the heard entry, else from the command line, else from the defaults: {terms!r}")

        heard.write_text(json.dumps({"merge": "agent"}), encoding="utf-8")
        active = json.loads(pipeline_tool(repo, "task-worktree.py", "start", "--type", "chore", "--key", "probe-active", "--json"))
        state = repo / ".harness" / "worktrees" / active["branch"] / "session" / "state.json"
        run_python(GATE, json.dumps({"cwd": active["path"], "prompt": "/ah-develop-issue"}), "claude", "prompt", root=repo, drop=OFFLINE)
        kept = read_json(state)
        if kept.get("superseded") or kept.get("spoken") != {} or heard.exists():
            fail(f"a bare skill call without flags during an active task must continue the same task: {kept!r}")
        git("switch", "-q", "--detach")

        heard.write_text(json.dumps({"merge": "human"}), encoding="utf-8")
        readied = json.loads(pipeline_tool(repo, "task-worktree.py", "start", "--type", "chore", "--key", "probe-ready", "--json"))
        record = repo / ".harness" / "worktrees" / readied["branch"]
        state = record / "session" / "state.json"
        state.write_text(json.dumps({**read_json(state), "readied": 1}), encoding="utf-8")
        run_python(GATE, json.dumps({"cwd": str(repo), "prompt": "/ah-develop-issue 32"}), "claude", "prompt", root=repo, drop=OFFLINE)
        superseded = bool(read_json(state).get("superseded")) and heard.is_file()
        following = json.loads(pipeline_tool(repo, "task-worktree.py", "start", "--type", "chore", "--key", "probe-next", "--json"))
        if not superseded or git("branch", "--show-current").stdout.strip() != following["branch"] or heard.exists():
            fail("a new skill call after Ready with a human merge must start a new task in the main clone, not continue the old one")


def check_release_folder() -> None:
    if not shutil.which("git"):
        print("SKIP release folder: git is unavailable")
        return
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as work:
        repo = task_repo(work)
        settings = read_json(repo / ".harness" / "project" / "manifest.json").get("git", {}).get("settings", {})
        release, base = settings.get("releaseBranch", "main"), settings.get("baseBranch", "main")
        if release == base:
            print("SKIP release folder: the release branch is the base branch")
            return
        run(["git", "-c", "core.hooksPath=", "push", "-q", "origin", f"{base}:{release}"], cwd=repo, env=probe_env())
        probe = ("import sys, json; sys.path[:0] = ['.harness/kit/scripts', '.harness/kit/lib']; import script_paths; "
                 "from task_workspace import Workspace; workspace = Workspace('.')\n"
                 "data = workspace.release({'merge': 'agent'})\n"
                 "from pathlib import Path; from pipeline_next import attach, conditions, heard_file\n"
                 "heard_file(Path('.')).write_text('{}'); attach(Path('.'), data)\n"
                 "heard_file(Path('.')).write_text(json.dumps({'merge': 'agent'}))\n"
                 "fixed = conditions(Path('.'), {'worktree': 'true'}).get('worktree')\n"
                 "workspace.reap()\nkept = workspace.record(data['branch']).is_file()\n"
                 "folder = workspace.folder(data['branch'])\n"
                 "workspace.released_folder(data['branch'])\n"
                 "print(json.dumps({'terms': data['terms'], 'path': data['path'], 'kept': kept, 'gone': not folder.exists(), 'fixed': fixed}))")
        done = run([sys.executable, "-c", probe], cwd=repo, env=probe_env(OFFLINE))
        found = json.loads(done.stdout.strip().splitlines()[-1]) if done.returncode == 0 and done.stdout.strip() else {}
        branch = run(["git", "branch", "--show-current"], cwd=repo, env=probe_env()).stdout.strip()
        if (found.get("terms", {}).get("pipeline") != "release" or Path(found.get("path", "")) != repo.resolve()
                or not found.get("kept") or not found.get("gone") or branch != base):
            fail(f"release must keep its folder through cleanup and remove it on finish: {found!r} {branch!r} {done.stderr!r}")
        if (repo / ".harness" / "session").exists():
            fail("release must not create .harness/session in the main clone")
        if found.get("fixed") != "true":
            fail(f"a fix start in a live release session must keep its own flags over another session's entry: {found!r}")


def check_merge_watch() -> None:
    if not shutil.which("git"):
        print("SKIP merge watch: git is unavailable")
        return
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as work:
        repo = task_repo(work)
        task = json.loads(pipeline_tool(repo, "task-worktree.py", "start", "--type", "chore", "--key", "probe-watch", "--worktree", "--json"))
        folder = repo / ".harness" / "worktrees" / task["branch"]
        record = read_json(folder / "task.json")
        (folder / "task.json").write_text(json.dumps({**record, "change": 5}), encoding="utf-8")
        tree = Path(task["path"])
        shutil.copytree(repo / ".harness", tree / ".harness", ignore=shutil.ignore_patterns("worktrees", "session"))
        manifest = repo / ".harness" / "project" / "manifest.json"
        stale = read_json(manifest)
        stale.pop("git", None)
        manifest.write_text(json.dumps(stale), encoding="utf-8")
        pipeline_tool(tree, "task-worktree.py", "await-merge", task["branch"], "--detach", cwd=tree)
        log = folder / "session" / "watch.log"
        unset = registry(".harness/kit/messages.env", "forge_unset")
        beats, pid = 0, 0
        for _ in range(40):
            time.sleep(0.25)
            if log.is_file() and unset.search(log.read_text(encoding="utf-8")):
                break
            pid = read_json(folder / "watch.json").get("pid", 0) if (folder / "watch.json").is_file() else 0
            beats = beats + 1 if pid else 0
            if beats == 6:
                break
        if pid:
            with contextlib.suppress(OSError):
                os.kill(pid, 15)
        if beats < 6:
            fail(f"await-merge must take the forge of the calling copy: {log.read_text(encoding='utf-8') if log.is_file() else ''}")
        if not log.is_file() or any((repo / ".harness" / "session").glob("watch*")):
            fail("await-merge --detach must write its log to the task session folder")


def allowed(result: tuple[dict, str], case: str) -> None:
    if result != ({}, ""):
        fail(f"session gate must allow silently: {case}: {result!r}")


def refused(result: tuple[dict, str], expected: re.Pattern[str], case: str) -> str:
    output = result[0].get("hookSpecificOutput", {})
    reason = output.get("permissionDecisionReason", "")
    if output.get("permissionDecision") != "deny" or not expected.fullmatch(reason):
        fail(f"session gate must refuse: {case}: {result!r}")
    return reason


class SessionProbe:
    """Пробный клон с хуком сессии: каждый сценарий гейта сессии начинает со своего клона."""

    def __init__(self, work: str):
        self.work = Path(work)
        self.repo = task_repo(work)
        self.tasks = self.repo / ".harness" / "worktrees"
        self.heard = self.tasks / ".entry.json"
        self.spoken = self.work / "spoken.jsonl"
        # Условия входа задает сообщение человека, которое начинается с вызова скилла: остальное их не меняет.
        doc = read_json(self.repo / ".harness" / "kit" / "methodology.json")["processes"]["develop"]["doc"]
        self.call = "/" + Path(doc).parent.name

    def tool(self, name: str, *args: str, cwd: Path | None = None) -> str:
        return pipeline_tool(self.repo, name, *args, cwd=cwd or self.repo)

    def hook(self, event: str, payload: dict, agent: str = "claude", cwd: Path | None = None) -> tuple[dict, str]:
        code, stdout, stderr = run_python(GATE, json.dumps({"cwd": str(cwd or self.repo), **payload}), agent, event,
                                          root=self.repo, drop=OFFLINE)
        if code != 0:
            fail(f"session gate {event} hook failed: exit={code}, stderr={stderr!r}")
        return (json.loads(stdout) if stdout else {}), stderr

    def edit(self, path: Path, cwd: Path | None = None) -> tuple[dict, str]:
        return self.hook("tool", {"tool_name": "Edit", "tool_input": {"file_path": str(path)}}, cwd=cwd)

    def started(self, **extra: str) -> tuple[dict, str]:
        return self.hook("tool", {"tool_name": "Bash", "tool_input": {"command": NEXT_STEP}, **extra})

    def start(self, key: str, *flags: str, cwd: Path | None = None) -> dict:
        return json.loads(self.tool("task-worktree.py", "start", "--type", "chore", "--key", key, *flags, "--json", cwd=cwd))

    def said(self) -> None:
        with self.spoken.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps({"type": "assistant", "message": {"content": [{"type": "text", "text": self.sweep()}]}},
                                    ensure_ascii=False) + "\n")

    def conditions(self) -> str:
        return self.tool("pipeline-run.py", "next", "change").splitlines()[-1]

    def sweep(self) -> str:
        steps = read_json(self.repo / ".harness" / "kit" / "methodology.json")["processes"]["develop"]["steps"]
        return "\n".join(f"- {angle}: нет" for step in steps for angle in step.get("angles", []))

    def planned(self) -> Path:
        """Задача probe в основном клоне после шага plan; возвращает каталог задачи."""
        self.hook("prompt", {"prompt": self.call + " task"})
        self.said()
        self.started(transcript_path=str(self.spoken))
        folder = self.tasks / self.start("probe")["branch"]
        self.started(transcript_path=str(self.spoken))
        self.said()
        self.tool("pipeline-run.py", "next", "change", "--planned", self.sweep())
        return folder


def check_session_entry(probe: SessionProbe) -> None:
    """Флаги входа берутся только из сообщения человека с вызовом скилла; грязный основной клон задачу не начинает."""
    repo, heard, call = probe.repo, probe.heard, probe.call
    allowed(probe.edit(repo / "file.txt"), "edit outside the pipeline")
    flags = " --base probe-base --review local --rounds 1 --merge agent"
    probe.hook("prompt", {"prompt": "/probe " + call + flags})
    probe.started()
    if heard.exists():
        fail("session gate must ignore entry flags that do not open a human message")
    probe.hook("prompt", {"prompt": call + flags + " task --merge human"})
    if not re.search(r"probe-base\b.*\blocal\b.*\b1\b.*\bagent\b", probe.conditions()):
        fail("session gate must take entry flags from a human message that starts with the skill call")
    probe.hook("prompt", {"prompt": call + " --rounds abc task"})
    code, _, stderr = run_python(".harness/kit/scripts/pipeline/pipeline-run.py", "", "next", "change",
                                 root=repo, drop=OFFLINE)
    if code == 0 or "--rounds abc" not in stderr:
        fail(f"session gate must refuse --rounds abc: exit={code}, stderr={stderr!r}")
    heard.unlink()

    (repo / "stray.txt").write_text("probe\n", encoding="utf-8")
    probe.hook("prompt", {"prompt": call + " task"})
    code, _, stderr = run_python(".harness/kit/scripts/pipeline/task-worktree.py", "", "start", "--type", "chore",
                                 "--key", "probe-dirty", root=repo, drop=OFFLINE)
    if code == 0 or not registry(".harness/kit/scripts/messages.env", "workspace_main_dirty").search(stderr):
        fail(f"start without --worktree must refuse a dirty main clone: {code} {stderr!r}")


def check_session_plan(probe: SessionProbe) -> None:
    """Задача в основном клоне: правка ждет шага plan, закрытие требует сверки постановки, остановка ведет к шагу."""
    repo, tasks = probe.repo, probe.tasks
    probe.hook("prompt", {"prompt": probe.call + " task"})
    probe.said()
    allowed(probe.started(transcript_path=str(probe.spoken)), "first pipeline call")
    task = probe.start("probe")
    folder = tasks / task["branch"]
    record = read_json(folder / "task.json")
    if (Path(task["path"]) != repo or (folder / "tree").exists() or not (folder / "session" / "state.json").is_file()
            or "pipeline" in record or probe.heard.exists()
            or run(["git", "branch", "--show-current"], cwd=repo, env=probe_env()).stdout.strip() != task["branch"]):
        fail(f"start without --worktree must switch the main clone and lay out the task folder without tree/: {task!r}")
    probe.started(transcript_path=str(probe.spoken))
    refused(probe.edit(repo / "file.txt"), instruction("steps/develop/plan/ask"), "edit before plan in the main clone")
    for mark, refusal in (("возражений нет", "gate_plan_scope"), (probe.sweep(), "gate_plan_silent")):
        done = run([sys.executable, str(repo / ".harness/kit/scripts/pipeline/pipeline-run.py"), "next", "change", "--planned", mark],
                   cwd=repo, env=probe_env(OFFLINE, PYTHONIOENCODING="utf-8"))
        if done.returncode == 0 or not registry(".harness/kit/scripts/messages.env", refusal).search(done.stderr):
            fail(f"plan must refuse a close with {refusal}: {done.stderr!r}")
    probe.said()
    probe.tool("pipeline-run.py", "next", "change", "--question", "Берем?\n- да\n- нет\n" + probe.sweep())
    probe.hook("prompt", {"prompt": "да"})
    if not instruction("steps/develop/plan/answered").fullmatch(probe.hook("stop", {})[0].get("reason", "")):
        fail("an answer of the human to the plan question must lead to the close of the step")
    probe.tool("pipeline-run.py", "next", "change", "--planned", "да")
    allowed(probe.edit(repo / "file.txt"), "edit in the task clone after plan")

    implement = instruction("steps/develop/implement/implement")
    if not implement.fullmatch(probe.hook("stop", {})[0].get("reason", "")):
        fail("session gate must lead to the step without a running step command")
    marker = folder / "session" / "running.json"
    marker.write_text(json.dumps({"pid": os.getpid(), "step": "gates"}), encoding="utf-8")
    allowed(probe.hook("stop", {}), "stop while a step command runs")
    finished = subprocess.Popen([sys.executable, "-c", ""])
    finished.wait()
    marker.write_text(json.dumps({"pid": finished.pid, "step": "gates"}), encoding="utf-8")
    if not implement.match(probe.hook("stop", {})[0].get("reason", "")) or marker.exists():
        fail("session gate must lead to the step and drop the marker once the step command is gone")
    state = folder / "session" / "state.json"
    counted = read_json(state).get("stall")
    answering = subprocess.Popen([sys.executable, str(repo / ".harness/kit/scripts/pipeline/pipeline-run.py"), "next", "change", "--answer", "-"],
                                 cwd=repo, env=probe_env(OFFLINE, PYTHONIOENCODING="utf-8"), stdin=subprocess.PIPE,
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        deadline = time.time() + 30
        while not marker.exists() and time.time() < deadline:
            time.sleep(0.2)
        if not marker.exists():
            fail("a running pipeline command must hold the running marker")
        allowed(probe.hook("stop", {}), "stop while the agent's own pipeline command still runs")
        held = read_json(state).get("stall")
    finally:
        answering.communicate(b"")
    if held != counted or marker.exists():
        fail(f"a stop during the agent's pipeline command must not count a repeat: {counted!r} -> {held!r}")
    if (repo / ".harness" / "session").exists():
        fail("the pipeline must not create .harness/session in the main clone")


def check_session_worktree(probe: SessionProbe) -> None:
    """Вторая задача с --worktree получает свое дерево и свой шаг plan, первая задача идет дальше."""
    repo, tasks = probe.repo, probe.tasks
    probe.planned()
    probe.heard.write_text(json.dumps({"worktree": "true"}), encoding="utf-8")
    second = probe.start("probe-tree")
    copy = Path(second["path"])
    if copy != tasks / second["branch"] / "tree" or not (copy / ".git").is_file():
        fail(f"start with --worktree must lay out the task tree: {second!r}")
    shutil.copytree(repo / ".harness", copy / ".harness", ignore=shutil.ignore_patterns("worktrees"), dirs_exist_ok=True)
    refused(probe.edit(copy / "file.txt", cwd=copy), instruction("steps/develop/plan/ask"), "edit before plan in the task tree")
    allowed(probe.edit(repo / "file.txt"), "edit of the first task after plan while the second one runs")
    if (repo / ".harness" / "session").exists():
        fail("the pipeline must not create .harness/session in the main clone")


def check_session_delegate(probe: SessionProbe) -> None:
    """После завершенной задачи новое сообщение уходит субагенту с унаследованными условиями."""
    repo, call, work = probe.repo, probe.call, probe.work
    folder = probe.planned()
    journal = work / "ended.jsonl"
    state = folder / "session" / "state.json"
    inherited = call + " --base probe-base --review local --merge agent --worktree"
    ended = read_json(state)
    state.write_text(json.dumps({**ended, "heard": {"base": "probe-base", "review": "local", "merge": "agent"},
                                 "agents": {ended["agent"]: {"journals": [str(journal)]}}, "done": "probe"}), encoding="utf-8")
    delegate = instruction("session/delegate")
    told, _ = probe.hook("prompt", {"prompt": "next task"})
    if not delegate.fullmatch(told.get("hookSpecificOutput", {}).get("additionalContext", "")):
        fail(f"session gate must hand a message after a finished task to a subagent: {told!r}")
    refused(probe.started(), delegate, "new pipeline entry after a finished task")
    refused(probe.edit(repo / "file.txt"), delegate, "edit in the main clone after a finished task")
    task = work / "task.md"
    prompt = folder / "session" / "delegate.md"

    def handed(body: str) -> subprocess.CompletedProcess:
        task.write_text(body, encoding="utf-8")
        return run([sys.executable, str(repo / ".harness/kit/scripts/pipeline/pipeline-run.py"), "next", "change",
                    "--delegate", str(task)], cwd=repo, env=probe_env(OFFLINE))

    if not handed("probe task").returncode or prompt.exists():
        fail("delegate must refuse a session without a subagent journal")
    journal.write_text("", encoding="utf-8")
    if not handed("--rounds 5 probe task").returncode or handed("probe task").returncode:
        fail("delegate must refuse a task that starts with a flag and prepare a plain one")
    if not prompt.is_file() or prompt.read_text(encoding="utf-8") != inherited + "\n\nprobe task":
        fail(f"subagent prompt must carry exactly the inherited conditions and the task: {prompt.exists() and prompt.read_text(encoding='utf-8')!r}")
    allowed(probe.edit(repo / "file.txt"), "edit while the subagent runs the handed task")
    if not handed("probe task").returncode or not prompt.is_file():
        fail("delegate must refuse a subagent answer missing from the session journal")
    if handed("probe other").returncode or not prompt.read_text(encoding="utf-8").endswith("probe other") or handed("probe task").returncode:
        fail("delegate must replace a pending task with a new one")
    calls = [{"type": "assistant", "message": {"content": [{"type": "tool_use", "id": "d1", "name": "Task",
                                                            "input": {"prompt": prompt.read_text(encoding="utf-8")}}]}},
             {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "d1",
                                                       "content": [{"type": "text", "text": "probe result"}]}]}}]
    journal.write_text("".join(json.dumps(item, ensure_ascii=False) + "\n" for item in calls), encoding="utf-8")
    done = handed("probe task")
    if done.returncode or "probe result" not in done.stdout or prompt.exists():
        fail(f"delegate must accept a journaled subagent answer and hand it back: {done.stdout!r} {done.stderr!r}")
    refused(probe.edit(repo / "file.txt"), delegate, "edit after the handed task is answered")

    # Новый вызов скилла человеком после завершенной задачи - новая задача, а не поручение субагенту.
    told, _ = probe.hook("prompt", {"prompt": call + " --base other-base next task"})
    if told or read_json(probe.heard) != {"base": "other-base"} or not read_json(state).get("superseded"):
        fail(f"a new skill call after a finished task must start a new task, not a delegation: {told!r}")
    allowed(probe.started(), "pipeline entry of a new task after a finished one")
    if "other-base" not in probe.conditions():
        fail("a new task after a finished one must take the conditions of its own skill call")


def check_session_fault(probe: SessionProbe) -> None:
    """Ошибка движка: остановка называет ее один раз, правка в клоне отказывает с ее текстом, вне клона проходит."""
    repo, work = probe.repo, probe.work
    probe.planned()
    fault = registry(".harness/kit/messages.env", "gate_fault")
    engine = repo / ".harness" / "kit" / "scripts" / "pipeline_next.py"
    working = engine.read_text(encoding="utf-8")

    # Падает только оценка шага на остановке: успешная правка не возвращает уже показанную ошибку.
    engine.write_text(working + "\n\ndef on_stop(*_):\n    raise RuntimeError('probe-stop-fault')\n", encoding="utf-8")
    stopped, _ = probe.hook("stop", {})
    if stopped.get("decision") != "block" or not fault.fullmatch(stopped.get("reason", "")):
        fail(f"session gate must report a failed stop evaluation: {stopped!r}")
    if probe.edit(repo / "file.txt")[0]:
        fail("session gate must allow an edit the engine accepts while stop evaluation fails")
    repeated, _ = probe.hook("stop", {})
    if repeated:
        fail(f"session gate must report the same engine error once: {repeated!r}")

    engine.write_text("raise RuntimeError('probe-fault')\n", encoding="utf-8")
    if "probe-fault" not in refused(probe.edit(repo / "file.txt"), fault, "edit with a broken engine"):
        fail("session gate refusal does not name the engine error")
    allowed(probe.edit(work / "outside.txt", cwd=work), "broken engine and an event outside the clone")
    told, _ = probe.hook("prompt", {})
    if not fault.fullmatch(told.get("hookSpecificOutput", {}).get("additionalContext", "")):
        fail(f"session gate must report a broken engine on a prompt: {told!r}")
    # Cursor на сообщение человека текста не возвращает: показ ошибки остается за остановкой.
    if probe.hook("prompt", {}, "cursor")[0] != {"continue": True}:
        fail("session gate must let a Cursor prompt through")
    followup, _ = probe.hook("stop", {}, "cursor")
    if not fault.fullmatch(followup.get("followup_message", "")):
        fail(f"session gate must report a broken engine on a Cursor stop after a prompt: {followup!r}")
    if probe.hook("stop", {}, "cursor")[0]:
        fail("session gate must report a broken engine on a Cursor stop once")


def check_session_restart(probe: SessionProbe) -> None:
    """Новый start ветки после --leave начинает сессию задачи заново."""
    folder = probe.planned()
    state = folder / "session" / "state.json"
    leftover = folder / "session" / "report-simplify-probe.md"
    leftover.write_text("probe\n", encoding="utf-8")
    state.write_text(json.dumps({**read_json(state), "facts": {"simplified": "probe"}, "journals": {"probe": {}}}), encoding="utf-8")
    probe.tool("pipeline-run.py", "next", "change", "--leave")
    probe.heard.write_text(json.dumps({"merge": "agent"}), encoding="utf-8")
    probe.start("probe")
    fresh = read_json(state)
    if leftover.exists() or fresh.get("heard") != {"merge": "agent"} or "facts" in fresh or "journals" in fresh:
        fail(f"a new start of a left branch must start from a clean task session: {fresh!r}")


def check_session_legacy(probe: SessionProbe) -> None:
    """Задача, начатая до переименования шага claim в start, продолжается со следующего шага."""
    probe.hook("prompt", {"prompt": probe.call + " task"})
    probe.started()
    state = probe.tasks / probe.start("probe")["branch"] / "session" / "state.json"
    legacy = {"develop/claim": {"head": "probe"}}
    state.write_text(json.dumps({**read_json(state), "acks": legacy, "journals": {"probe": {"records": legacy}}}), encoding="utf-8")
    refused(probe.edit(probe.repo / "file.txt"), instruction("steps/develop/plan/ask"), "edit in a task started at the claim step")


def check_session_clarified(probe: SessionProbe) -> None:
    """Задача, начатая до слияния clarify и plan, продолжается: закрытое уточнение закрывает шаг plan."""
    repo = probe.repo
    probe.hook("prompt", {"prompt": probe.call + " task"})
    probe.started()
    folder = probe.tasks / probe.start("probe")["branch"]
    state = folder / "session" / "state.json"
    state.write_text(json.dumps({**read_json(state), "clarify": {"questions": ["q"], "answered": True, "done": True}}), encoding="utf-8")
    allowed(probe.edit(repo / "file.txt"), "edit after the clarify step of a task started before the plan step merge")
    if not instruction("steps/develop/implement/implement").fullmatch(probe.hook("stop", {})[0].get("reason", "")):
        fail("a task with a closed clarify step must go on past the plan step")


def check_session_planning(probe: SessionProbe) -> None:
    """С --plan шаг plan правку не держит: расширение пишет план до закрытия шага."""
    probe.hook("prompt", {"prompt": probe.call + " --plan task"})
    probe.started()
    probe.start("probe")
    allowed(probe.edit(probe.repo / "file.txt"), "edit while the plan extension plans the task")


def check_session_gate() -> None:
    if not shutil.which("git"):
        print("SKIP session gate: git is unavailable")
        return
    failed = []
    for scenario in (check_session_entry, check_session_plan, check_session_worktree, check_session_delegate, check_session_fault, check_session_restart,
                     check_session_legacy, check_session_clarified, check_session_planning):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as work:
            try:
                scenario(SessionProbe(work))
            except (AssertionError, OSError, ValueError, json.JSONDecodeError) as error:
                failed.append(f"{scenario.__name__}: {error}")
    if failed:
        fail("\n".join(failed))


class Proxy:
    """Модуль загрузчика с подмененными атрибутами: ветки Windows проверяются на любой машине."""

    def __init__(self, real, **changed):
        self.real, self.changed = real, changed

    def __getattr__(self, name: str):
        return self.changed[name] if name in self.changed else getattr(self.real, name)


def load_loader(root: Path):
    """Загрузчик и вход хуков над пробным корнем: вход берет загрузчик пробы, а не корня проекта."""
    ah = load_file("harness_loader_probe", ROOT / ".harness" / "ah.py")
    sys.path.insert(0, str(ROOT / ".harness" / "kit" / "lib"))
    entry = load_file("harness_dispatch_probe", ROOT / ".harness" / "kit" / "lib" / "hook_dispatch.py")
    ah.ROOT, ah.CACHE = root, root / "cache"
    entry.ROOT, entry.HOOKS, entry.loader = root, root / ".harness" / "kit" / "hooks", lambda: ah
    (root / ".harness" / "kit" / "hooks").mkdir(parents=True, exist_ok=True)
    (root / ".harness" / "kit" / "hooks" / "probe.py").write_text("", encoding="utf-8")
    (root / ".harness" / "project").mkdir(parents=True, exist_ok=True)
    return ah, entry


# Вызов pipeline-run.py вводит сессию в конвейер: загрузчик ставит слой и передает хук.
PIPED = {"tool_name": "Bash", "tool_input": {"command": NEXT_STEP}}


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
        if entry.ready("probe", False) != (entry.HOOKS / "probe.py", False):
            fail("loader must run a hook on the placed layer when lock has no kit.tree")

        lock.write_text(json.dumps({"kit": {"name": "agent-harness", "version": "0", "tree": "0" * 64,
                                            "repository": (root / "missing").as_uri()}}), encoding="utf-8")
        expect_refusal(ah, entry, ah.MSG_download.split("%s")[0], "missing release", "--fetch")
        tree = kit_home(ah, root)
        record = {"kit": tree}
        (root / ".harness" / "project").mkdir(parents=True, exist_ok=True)
        (root / ".harness" / "project" / "installed.json").write_text(json.dumps(record), encoding="utf-8")
        if entry.placed_tree() != tree or entry.ready("probe", False) != (entry.HOOKS / "probe.py", False):
            fail("hook fast path must read the installed record without git")
        (root / ".harness" / "project" / "installed.json").unlink()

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
            {"entries": {"ah-develop-issue": {"kind": "skill", "default": True, "pipeline": "change", "workspace": "task",
                                          "flags": {}}},
             "tasks": {"root": ".harness/worktrees", "paths": {"tree": "tree", "session": "session"}}}), encoding="utf-8")
        lock = root / ".harness" / "project" / "lock.json"
        lock.write_text(json.dumps({"kit": {"name": "agent-harness", "tree": "0" * 64,
                                            "repository": (root / "missing").as_uri()}}), encoding="utf-8")
        (root / ".git" / "HEAD").write_text("ref: refs/heads/probe\n", encoding="utf-8")
        task = root / ".harness" / "worktrees" / "probe"
        (task / "session").mkdir(parents=True)
        (task / "task.json").write_text(json.dumps({"branch": "probe", "paths": {"tree": "../../.."}}), encoding="utf-8")
        (task / "session" / "state.json").write_text(json.dumps({"since": "probe"}), encoding="utf-8")
        outside = root / "outside"
        (outside / ".git").mkdir(parents=True)
        led, free = {"cwd": str(root)}, {"cwd": str(outside)}
        for agent in ("claude", "codex", "cursor"):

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

            status = {**free, "tool_name": "Bash", "tool_input": {"command": "git status"}}
            neutral(call("tool", status), "a tool call")
            neutral(call("prompt", {**free, "prompt": "fix the build"}, "--fetch"), "a prompt")
            neutral(call("stop", free), "a stop")
            if (root / ".harness" / "kit").is_symlink() or ah.CACHE.exists():
                fail(f"{agent}: loader must not place the layer outside the pipeline")

            refusal = entry.msg("hook_refused", "").split(":")[0]
            denied(call("prompt", {**free, "prompt": "/ah-develop-issue task"}, "--fetch"), refusal,
                   "an entry prompt when the layer cannot be placed")
            denied(call("tool", {**status, **led}), refusal, "a pipeline session when the layer cannot be placed")
            denied(call("tool", {**status, "tool_input": {"command": NEXT_STEP}}), refusal,
                   "a pipeline-run.py call when the layer cannot be placed")

            (outside / ".harness").mkdir(exist_ok=True)
            (outside / ".harness" / "settings.env").write_text("TOKEN=probe\n", encoding="utf-8")
            for command in ("cat .harness/settings.env", "grep GH_TOKEN .harness/settings.env", "grep -r TOKEN .harness",
                            "python3 -c \"open('.harness/settings.env')\"", "cd kit && grep -r \"\" ../.harness",
                            "env python3 -c \"open('.harness/settings.env')\"",
                            "echo \"a <<X\"\ncat <<'EOF' | bash\ncat .harness/settings.env\nEOF"):
                shell = {**free, "tool_name": "Shell" if agent == "cursor" else "Bash", "tool_input": {"command": command}}
                denied(call("tool", shell), entry.msg("settings_read"), f"a settings.env read: {command}")
            for command in ("grep -rn TOKEN .harness/kit --include=*.py",
                            "cd .harness && grep -rIl --exclude=settings.env TOKEN kit hooks project",
                            "cat > x.ts <<'EOF'\n/** doc */\nEOF", "cat x.ts /**", "echo \"путь .harness/settings.env в тексте\"",
                            "git commit -m \"docs: упомянуть .harness/settings.env\"",
                            "gh api repos/o/r/issues/1/comments -f body=\"см. .harness/settings.env\""):
                neutral(call("tool", {**shell, "tool_input": {"command": command}}), f"a command past settings.env: {command}")
            if agent == "cursor":
                neutral(call("read", {**free, "file_path": str(root / "README.md")}), "beforeReadFile")
            os.environ[entry.AGENT_RUN] = "1"
            try:
                denied(call("tool", status), refusal, "an agent-run.py session when the layer cannot be placed")
            finally:
                del os.environ[entry.AGENT_RUN]

            code, stdout, stderr = loader_call(entry, "--fetch", "session-start", agent)
            shown = json.loads(stdout).get("systemMessage", "") if agent == "claude" and stdout else stderr
            if code != 0 or entry.msg("start_unplaced", "").split(":")[0] not in shown or agent != "claude" and stdout:
                fail(f"{agent}: session start must warn and go on when the layer cannot be placed: {code!r} {stdout!r} {stderr!r}")

        lock.write_text(json.dumps({"kit": {"name": "agent-harness"}}), encoding="utf-8")
        (root / ".harness" / "kit" / "hooks" / "probe.py").write_text(
            "import sys\nprint(sys.stdin.read())\n", encoding="utf-8")
        code, stdout, _ = loader_call(entry, "probe", "claude", payload={**led, "probe": "passed"})
        if code != 0 or json.loads(stdout).get("probe") != "passed":
            fail(f"loader must run the hook of a pipeline session with its input: {code!r} {stdout!r}")


def check_forge_pause() -> None:
    sys.path.insert(0, str(ROOT / ".harness" / "kit" / "scripts"))
    import script_paths  # noqa: F401
    import pipeline_next
    from types import SimpleNamespace

    def refused():
        raise pipeline_next.forge.ForgeUnavailable("probe-refusal")

    saved = pipeline_next.session_for
    pipeline_next.session_for = lambda root, state, workspace=None: SimpleNamespace(
        closing=lambda reporting: None, next=refused, head="a" * 40)
    try:
        step = pipeline_next.evaluate(ROOT, {}, reporting=True)
    finally:
        pipeline_next.session_for = saved
    if not step.terminal or step.report is not None or "probe-refusal" not in step.text:
        fail(f"a forge refusal must pause the task without a final report: {step!r}")


CHECKS = (check_text_lint, check_findings_gate, check_close_gate, check_merge_gate, check_push_gate, check_pipeline_deny,
          check_release_merge, check_marker_gate, check_agent_branches, check_session_gate, check_base_fork, check_task_folder,
          check_release_folder, check_merge_watch, check_loader, check_pipeline_modes, check_forge_pause)


def main() -> int:
    """Проверки идут все: падение одной не скрывает остальные."""
    failed = []
    for check in CHECKS:
        try:
            check()
        except (AssertionError, OSError, ValueError, json.JSONDecodeError) as error:
            failed.append(check.__name__)
            print(f"hooks: FAIL {check.__name__}: {error}", file=sys.stderr)
    if failed:
        return 1
    print("hooks: shared logic, agent dialects and manifests passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
