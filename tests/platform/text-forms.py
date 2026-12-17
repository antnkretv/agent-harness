#!/usr/bin/env python3
"""Правило чеклиста описания PR в команде render установленного дерева.

Заготовка описания PR, из которой удалены пункты чеклиста вне набора типов
изменения, проходит; оставленный неотмеченным пункт без причины render отклоняет.

    python3 .harness/tests/text-forms.py
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from types import SimpleNamespace
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / ".harness" / "kit" / "scripts"
TEXT = SCRIPTS / "text_templates.py"
sys.path[:0] = [str(SCRIPTS)]
import script_paths  # noqa: E402,F401
from manifest import session_folder  # noqa: E402
import session_log  # noqa: E402
from text_forms import FILL, WHEN  # noqa: E402

failed = 0
checked = 0


def report(name: str, passed: bool, detail: str = "") -> None:
    global failed, checked
    checked += 1
    if not passed:
        failed += 1
        print(f"  FAIL  {name}\n        {detail.strip()}", file=sys.stderr)


def text(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(TEXT), *args], cwd=ROOT, capture_output=True, text=True,
                          encoding="utf-8")


def sections(form: str) -> list[list[str]]:
    found: list[list[str]] = [[]]
    for line in form.split("\n"):
        if line.startswith("## "):
            found.append([])
        found[-1].append(line)
    return found


def filled(form: str, kind: str = "docs", kept: bool = False) -> str:
    """Заполняет заготовку, как ее заполняет автор: необязательные разделы сняты, отмечен тип kind,
    пункт чеклиста из набора отмечен, вне набора удален или оставлен неотмеченным без причины."""
    lines: list[str] = []
    for section in sections(form):
        if "<!-- optional -->" in section:
            continue
        for number, line in enumerate(section):
            if line == FILL and number and section[number - 1].startswith("| ---"):
                line = "|" + " текст |" * section[number - 1].count("---")
            elif line.startswith("- [ ] ") and "<!-- pick: some -->" in section:
                line = line.replace("- [ ] ", "- [x] ", 1) if line[6:].split()[0] == kind else ""
            elif line.startswith("- [ ] ") and "<!-- pick: all -->" in section:
                keys = WHEN.search(line)
                if not keys or kind in keys.group(1).split():
                    line = line.replace("- [ ] ", "- [x] ", 1)
                elif not kept:
                    line = ""
            lines.append(line.replace(FILL, "текст"))
    return "\n".join(lines)


def skeleton(name: str) -> tuple[str, str]:
    done = text("form", name)
    return (done.stdout, "") if done.returncode == 0 else ("", done.stderr)


def checklist_cases(work: Path) -> None:
    blank, refusal = skeleton("ChangeBody")
    source = work / "body.md"
    source.write_text(filled(blank), encoding="utf-8")
    done = text("render", "change/description", "--set-file", f"ChangeBody={source}")
    report("заготовка описания PR без пунктов вне набора собирается", bool(blank) and done.returncode == 0,
           refusal or done.stderr)
    source.write_text(filled(blank, kept=True), encoding="utf-8")
    done = text("render", "change/description", "--set-file", f"ChangeBody={source}")
    report("оставленный неотмеченным пункт чеклиста без причины отклонен", done.returncode == 1 and "Невыполнимо" in done.stderr,
           done.stderr)


def git(*args: str, cwd: Path = ROOT) -> str:
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, encoding="utf-8", check=True).stdout.strip()


def journaled(journal: Path, prompt: Path, answer: str, form: str = "content") -> None:
    content = [{"type": "text", "text": answer}] if form == "content" else "The report was delivered (its SubagentHandback call)."
    results = {"content": {}, "string": {"handbackReport": answer}, "object": {"handbackReport": {"text": answer, "toolUseId": "h"}},
               "replayed": {"handbackReport": {"text": answer, "toolUseId": "h"}},
               "background": {"status": "async_launched", "agentId": f"a{prompt.name}"}, **dict.fromkeys(("handback", "final", "stub"), {"agentId": f"a{prompt.name}"}),
               "subagent": {"isAsync": True, "status": "async_launched", "agentId": f"a{prompt.name}"}}
    calls = [{"type": "assistant", "message": {"content": [{"type": "tool_use", "id": f"t{prompt.name}", "name": "Task" if form == "content" else "Agent",
                                                            "input": {"prompt": prompt.read_text(encoding="utf-8")}}]}},
             {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": f"t{prompt.name}", "content": content}]},
              "toolUseResult": results[form]}]
    if form == "replayed":
        calls.append({"type": "api-request-blob", "message": {"content": [{"type": "tool_result", "tool_use_id": f"t{prompt.name}",
                                                                           "content": content}]}})
    if form in ("background", "handback"):
        calls.append({"type": "attachment", "attachment": {"type": "queued_command", "origin": {
            "kind": "peer", "from": f"a{prompt.name}", "handback": True, "handbackReportText": answer}}})
    own = journal.with_suffix("") / "subagents" / f"agent-a{prompt.name}.jsonl"
    side = {"isSidechain": True, "agentId": f"a{prompt.name}"}
    if form == "final":
        own.parent.mkdir(parents=True, exist_ok=True)
        own.write_text(json.dumps({"type": "assistant", **side, "message": {"content": [{"type": "text", "text": answer}]}},
                                  ensure_ascii=False) + "\n", encoding="utf-8")
    if form == "subagent":
        own.parent.mkdir(parents=True, exist_ok=True)
        own.write_text("".join(json.dumps(item, ensure_ascii=False) + "\n" for item in (
            {"type": "assistant", **side, "message": {"content": [{"type": "text", "text": "Сверяю дифф."}]}},
            {"type": "assistant", **side, "message": {"content": [{"type": "tool_use", "id": "h", "name": "SubagentHandback",
                                                                  "input": {"message": answer}}]}},
            {"type": "user", **side, "message": {"content": [{"type": "tool_result", "tool_use_id": "h",
                                                             "content": [{"type": "text", "text": '{"success":true}'}]}]}})), encoding="utf-8")
    with journal.open("a", encoding="utf-8") as handle:
        handle.write("".join(json.dumps(item, ensure_ascii=False) + "\n" for item in calls))


def edit_cases(work: Path) -> None:
    import agent_results
    import facts_change

    tree, branch = work / "tree", f"probe-forms-{os.getpid()}"
    git("worktree", "add", "-q", "-b", branch, str(tree), "HEAD")
    folder = Path(ROOT, ".harness", "worktrees", branch)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "task.json").write_text(json.dumps({"branch": branch, "base": "HEAD",
                                                  "paths": {"tree": os.path.relpath(tree, folder)}}), encoding="utf-8")
    try:
        if not (tree / ".harness" / "kit").exists():
            (tree / ".harness" / "kit").symlink_to((ROOT / ".harness" / "kit").resolve())
        angles = facts_change.processes()["simplification"]["angles"]
        answer = "\n".join([f"- {angles[0]}: правка: `app.py`: общий хелпер вместо копии"]
                           + [f"- {angle}: нет: дифф угла не касается" for angle in angles[1:]])
        journal = work / "session.jsonl"
        journal.write_text("", encoding="utf-8")
        facts: dict = {}
        state = {"rounds": [], "entry": {}, "agent": "claude-code", "agents": {"claude-code": {"journals": [str(journal)]}}, "facts": facts}
        sessions = session_folder(tree)
        sessions.mkdir(parents=True, exist_ok=True)
        context = SimpleNamespace(path=tree, data={"branch": branch, "base": "HEAD", "path": str(tree)}, state=state, pull=object(),
                                  head=git("rev-parse", "HEAD", cwd=tree), session_file=lambda name: sessions / name,
                                  remembered=lambda name, default=None: facts.get(name, default),
                                  keep=lambda **fields: facts.update(fields))
        step = next(step for step in facts_change.processes()["develop"]["steps"] if "planned" in step["done"])
        context.step_of = lambda fact: step
        sweep = "\n".join(f"- {angle}: нет" for angle in step["angles"])
        objection = sweep.replace(": нет", ": пробел: лучше общий хелпер", 1)
        question = "Подтверждаете спеку?\n- да, по спеке к плану\n- нет, правки: ..."

        def plan(*asked: str, planned: str = "") -> bool:
            changes = []
            done = accepted(lambda: changes.append(facts_change.note_plan(context, None, SimpleNamespace(question=list(asked), planned=planned))))
            for change in filter(None, changes):
                change(state)
            return done

        shown = facts_change.scope_values(step, {"questions": [question + "\n" + sweep]})
        report("ожидание ответа выводит варианты вопроса отдельно от сверки", (question, sweep),
               (shown["PlanQuestions"], shown["PlanScope"]))
        marks = [plan("Подтверждаете спеку?"), plan("Подтверждаете спеку?\n" + sweep), plan(planned="возражений нет"), plan(question)]
        report("вопрос без вариантов, сверка вместо вариантов и закрытие без сверки отклоняются",
               marks == [False, False, False, True], str(marks))
        facts_change.answered(state)
        marks = [plan(planned=sweep)]
        journal.write_text(json.dumps({"type": "assistant", "message": {"content": [{"type": "text", "text": sweep}]}},
                                      ensure_ascii=False) + "\n", encoding="utf-8")
        marks += [plan(planned=sweep), state["plan"].get("done")]
        report("закрытие без сообщения человеку отклоняется, после него сверка закрывает шаг", marks == [False, True, True], str(marks))
        explained = "\n".join(f"- {angle}: нет - угол не задет" for angle in step["angles"])
        caveat = explained.replace("нет - угол не задет", "нет, но надо уточнить API", 1)
        state["plan"] = {}
        journal.write_text(json.dumps({"type": "assistant", "message": {"content": [{"type": "text", "text": caveat}]}},
                                      ensure_ascii=False) + "\n", encoding="utf-8")
        refused = plan(planned=caveat)
        state["plan"] = {}
        journal.write_text(json.dumps({"type": "assistant", "message": {"content": [{"type": "text", "text": explained}]}},
                                      ensure_ascii=False) + "\n", encoding="utf-8")
        report("нет с пояснением - это нет, а нет с оговоркой - возражение", (False, True, True),
               (refused, plan(planned=explained), state["plan"].get("done")))
        state["plan"] = {}
        marks = [plan(question), facts_change.answered(state), plan(planned=objection),
                 plan(question.replace("спеку", "план") + "\n" + objection), plan(planned="готово"), bool(state["plan"].get("done"))]
        facts_change.answered(state)
        marks += [plan(planned="готово"), state["plan"].get("done")]
        report("возражение без своего вопроса не закрывает шаг, вопрос со сверкой закрывает его после ответа",
               marks == [True, None, False, True, False, False, True, True], str(marks))

        def run(name: str) -> bool:
            changes = []
            done = accepted(lambda: changes.append(facts_change.subagent(context, SimpleNamespace(key=f"simplification/{name}"), None,
                                                                         head=context.head)))
            for change in filter(None, changes):
                change(state)
            return done

        def prepare(name: str) -> None:
            change = facts_change.subagent(context, SimpleNamespace(key=f"simplification/{name}"), None, head=context.head)
            change(state)

        def commit(title: str) -> None:
            git("-c", f"core.hooksPath={tree / 'none'}", "commit", "-q", "--allow-empty", "-m", title, cwd=tree)
            context.head = git("rev-parse", "HEAD", cwd=tree)

        check = facts_change.edited("simplify")
        outcome = check(context, {}, {})
        report("шаг без отчета зовет субагента упрощения", outcome.variant == "launch", str(outcome))
        prompt, response = facts_change.edit_files(context, "simplify")
        prepare("simplify")
        given = prompt.read_text(encoding="utf-8")
        before = context.head
        commit("refactor: упрощение")
        report("без вызова субагента в журнале сессии шаг не закрыт, выданный промпт не меняется",
               not run("simplify") and check(context, {}, {}).variant == "launch" and prompt.read_text(encoding="utf-8") == given)
        other = work / "other.prompt.md"
        other.write_text("другой промпт", encoding="utf-8")
        journaled(journal, other, answer)
        report("вызов субагента с другим промптом шаг не закрывает", not run("simplify") and check(context, {}, {}).variant == "launch")
        journaled(journal, prompt, answer)
        report("ответ субагента с промптом шага из журнала скрипт сам пишет в файл ответа и отчет",
               run("simplify") and response.read_text(encoding="utf-8") == answer + "\n")
        outcome = check(context, {}, {})
        path = Path(outcome.values.get("ReportPath", ""))
        report("отчет субагента скрипт пишет в каталог сессий с меткой SHA головы после его коммита",
               (outcome.variant, outcome.values.get("ReportLines")) == ("answer", "1") and before != context.head and path.is_file()
               and f'"SHA": "{context.head}"' in path.read_text(encoding="utf-8"), str(outcome))
        args = SimpleNamespace(answer=["1: принято"])
        report("ответ не по форме строки отклонен", not accepted(lambda: facts_change.answer(context, None, args, head=context.head)))
        args.answer = ["1: оставлено"]
        report("ответ на строку с правкой принят", accepted(lambda: facts_change.answer(context, None, args, head=context.head)))
        report("с ответом на каждую строку шаг закрыт без сборки", check(context, {}, {}) is None)
        numbers = agent_results.classes(facts_change.self_check_points(context))
        prepare("self-check")
        prompt = facts_change.edit_files(context, "self-check")[0]
        answer = "\n".join([f"- {numbers[0]}: находка: тело PR без адреса замены"]
                           + [f"- {number}: нет: дифф пункта не касается" for number in numbers[1:]])
        journal.write_text("", encoding="utf-8")
        journaled(journal, prompt, answer, "stub")
        report("заглушка доставки отчета без самого отчета самопроверку не закрывает", not run("self-check"))
        for form in ("subagent", "string", "object", "replayed", "background", "handback", "final"):
            if "self-check" not in facts:
                prepare("self-check")
            journal.write_text("", encoding="utf-8")
            journaled(journal, prompt, answer, form)
            report(f"самопроверку закрывает вызов субагента с ее промптом и отчетом в журнале формы {form}", run("self-check"))
        reported = context.head
        commit("fix: самопроверка")
        args.answer = [f"{numbers[0]}: исправлено: {reported[:12]}"]
        stale = accepted(lambda: facts_change.answer(context, None, args, head=context.head))
        args.answer = [f"{numbers[0]}: исправлено: {context.head[:12]}"]
        report("находку самопроверки закрывает ответ с коммитом после отчета, а не коммит до него",
               not stale and facts_change.edited("self-check")(context, {}, {}).variant == "answer"
               and accepted(lambda: facts_change.answer(context, None, args, head=context.head))
               and facts_change.edited("self-check")(context, {}, {}) is None)
        form, _ = skeleton("ChangeBody")
        source = work / "body.md"
        source.write_text(filled(form), encoding="utf-8")
        done = subprocess.run([sys.executable, str(tree / ".harness/kit/scripts/text_templates.py"), "render", "change/description",
                               "--set-file", f"ChangeBody={source}"], cwd=tree, capture_output=True, text=True, encoding="utf-8")
        described = done.stdout if done.returncode == 0 else done.stderr
        report("описание PR берет отчеты скрипта с ответами основного агента", "оставлено" in described
               and "исправлено" in described, described)
        context.pull = None
        commit("fix: правка после упрощения")
        report("коммит после упрощения шаг упрощения не открывает", check(context, {}, {}) is None)

        def answered(name: str, lines: list[str]) -> bool:
            prompt = facts_change.issued(context, name)
            journal.write_text("", encoding="utf-8")
            journaled(journal, prompt, "\n".join(lines))
            return run(name)

        facts.pop("self-checked", None)
        for kept in sessions.glob("report-self-check-*.md"):
            kept.unlink()
        prepare("self-check")
        prompt = facts_change.edit_files(context, "self-check")[0]
        asked = prompt.read_text(encoding="utf-8")
        clean = [f"- {number}: нет: дифф пункта не касается" for number in numbers]
        refused = not answered("self-check", [f"- {numbers[0]}: нет: вынесено отдельной задачей"] + clean[1:])
        fresh = facts_change.issued(context, "self-check")
        report("отчет шага с отсрочкой не принят, выданный промпт цел, отказ несет новый промпт перезапуска",
               refused and prompt.read_text(encoding="utf-8") == asked and fresh != prompt
               and fresh.read_text(encoding="utf-8").startswith(asked + "\n\n")
               and facts_change.edited("self-check")(context, {}, {}).values.get("PromptPath") == fresh)
        report("перезапуск шага с отказом дает новый отчет той же головы, пронумерованные промпты сняты",
               answered("self-check", clean) and facts_change.edited("self-check")(context, {}, {}) is None
               and facts_change.issued(context, "self-check") == prompt)
        done = subprocess.run([sys.executable, str(tree / ".harness/kit/scripts/text_templates.py"), "render", "change/description",
                               "--set-file", f"ChangeBody={source}"], cwd=tree, capture_output=True, text=True, encoding="utf-8")
        report("после перезапуска шага описание PR собирается без отсрочки",
               done.returncode == 0 and "отдельной задачей" not in done.stdout, done.stderr)
        commit("fix: правка после самопроверки")
        report("коммит после самопроверки ее не открывает", facts_change.edited("self-check")(context, {}, {}) is None)
        facts.pop("simplified", None)
        for kept in sessions.glob("report-simplify-*.md"):
            kept.unlink()
        state["agent"] = "cursor"
        prepare("simplify")
        response = facts_change.edit_files(context, "simplify")[1]
        full = "\n".join(f"- {angle}: нет: дифф угла не касается" for angle in angles)

        def handed(text: str) -> None:
            response.write_text(text + "\n", encoding="utf-8")
            state.setdefault("answers", {})[str(response)] = session_log.answer_digest(text)

        response.write_text(full + "\n", encoding="utf-8")
        manual = not run("simplify")
        handed(f"- {angles[0]}: нет: дифф угла не касается")
        refused = not run("simplify")
        handed(full)
        report("агент без журнала закрывает упрощение ответом из stdin с первого раза, ответ без строк на пункты и файл не через --answer - отклонены",
               (manual, refused, run("simplify"), check(context, {}, {})) == (True, True, True, None))
    finally:
        git("worktree", "remove", "--force", str(tree))
        git("branch", "-D", branch)
        shutil.rmtree(folder, ignore_errors=True)


def accepted(call) -> bool:
    try:
        call()
    except RuntimeError:
        return False
    return True


COPY = "HARNESS_PROBE_COPY"


def on_copy() -> int:
    """Сценарии заводят ветку и worktree: скрипт перезапускается в копии слоя, дерево запуска не меняется."""
    with tempfile.TemporaryDirectory() as work:
        repo = Path(work) / "repo"
        shutil.copytree(ROOT / ".harness", repo / ".harness", ignore=shutil.ignore_patterns("__pycache__", "worktrees"))
        tracked = git("ls-files", "--", ".harness", ".gitignore").splitlines()
        if (ROOT / ".gitignore").is_file():
            shutil.copy2(ROOT / ".gitignore", repo / ".gitignore")
        git("init", "-q", cwd=repo)
        exclude = Path(git("rev-parse", "--path-format=absolute", "--git-path", "info/exclude"))
        if exclude.is_file():
            shutil.copy2(exclude, repo / ".git" / "info" / "exclude")
        for args in (["add", "-f", "--", *tracked],
                     ["-c", "user.name=probe", "-c", "user.email=probe@example.invalid", "-c", "core.hooksPath=",
                      "commit", "-q", "--allow-empty", "-m", "chore: probe"]):
            git(*args, cwd=repo)
        return subprocess.run([sys.executable, str(repo / ".harness" / "tests" / Path(__file__).name)],
                              env={**os.environ, COPY: "1"}, check=False).returncode


def main() -> int:
    if not os.environ.get(COPY):
        return on_copy()
    with tempfile.TemporaryDirectory() as folder:
        checklist_cases(Path(folder))
        edit_cases(Path(folder))
    if failed:
        print(f"text-forms: провалено {failed} из {checked}", file=sys.stderr)
        return 1
    print(f"text-forms: {checked} проверок пройдено")
    return 0


if __name__ == "__main__":
    sys.exit(main())
