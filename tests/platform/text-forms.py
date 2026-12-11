#!/usr/bin/env python3
"""Правило чеклиста описания PR в команде render установленного дерева.

Заготовка описания PR, из которой удалены пункты чеклиста вне набора типов
изменения, проходит; оставленный неотмеченным пункт без причины render отклоняет.

    python3 .harness/tests/text-forms.py
"""

from __future__ import annotations

import json
import os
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
    return (Path(done.stdout.strip()).read_text(encoding="utf-8"), "") if done.returncode == 0 else ("", done.stderr)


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


def stub(work: Path) -> Path:
    folder = work / "bin"
    folder.mkdir(exist_ok=True)
    calls = work / "calls.json"
    path = folder / "claude"
    path.write_text("#!" + sys.executable + "\nimport json, subprocess, sys\nfrom pathlib import Path\n"
                    f"Path({str(calls)!r}).write_text(json.dumps(sys.argv[1:]))\nsys.stdin.read()\n"
                    "subprocess.run(['git', '-c', 'core.hooksPath=' + str(Path.cwd() / 'none'), 'commit', '-q', '--allow-empty', '-m',"
                    " 'refactor: упрощение'], check=True)\n"
                    "print(json.dumps({'type': 'result', 'subtype': 'success', 'is_error': False,"
                    f" 'result': Path({str(work / 'result.md')!r}).read_text(encoding='utf-8')}}))\n",
                    encoding="utf-8")
    path.chmod(0o755)
    return calls


def edit_cases(work: Path) -> None:
    import agent_results
    import facts_change
    import process_config

    tree = work / "tree"
    git("worktree", "add", "-q", "--detach", str(tree), "HEAD")
    try:
        if not (tree / ".harness" / "kit").exists():
            (tree / ".harness" / "kit").symlink_to((ROOT / ".harness" / "kit").resolve())
        angles = facts_change.processes()["simplification"]["angles"]
        lines = [f"- {angles[0]}: правка: `app.py`: общий хелпер вместо копии"] + [f"- {angle}: нет: дифф угла не касается" for angle in angles[1:]]
        calls = stub(work)
        (work / "result.md").write_text("Готово.\n\n" + "\n".join(lines), encoding="utf-8")
        os.environ.update(PATH=f"{work / 'bin'}{os.pathsep}{os.environ.get('PATH', '')}", CI="")
        process_config.ci_kind = lambda role: "claude-code"
        facts: dict = {}
        context = SimpleNamespace(path=tree, data={"branch": "", "base": "HEAD", "path": str(tree)}, state={"rounds": [], "entry": {}},
                                  head=git("rev-parse", "HEAD", cwd=tree), state_path=lambda suffix: work / ("state" + suffix),
                                  remembered=lambda name, default=None: facts.get(name, default))
        check = facts_change.edited("simplify")
        outcome = check(context, {}, {})
        report("шаг без отчета агента запускает агента упрощения", outcome.variant == "launch", str(outcome))
        before = context.head
        facts_change.edit_agent(context, SimpleNamespace(key="simplification/simplify"), None, head=before)
        argv = json.loads(calls.read_text(encoding="utf-8")) if calls.is_file() else []
        denied = argv[argv.index("--disallowedTools") + 1].split(",") if "--disallowedTools" in argv else []
        allowed = argv[argv.index("--allowedTools") + 1].split(",") if "--allowedTools" in argv else []
        report("агент упрощения идет профилем правок: Edit и Write разрешены, push и смена ветки запрещены",
               "Edit" in allowed and "Write" in allowed and not {"Edit", "Write"} & set(denied)
               and {"Bash(git push:*)", "Bash(git checkout:*)", "Bash(git switch:*)"} <= set(denied), str(argv))
        context.head = git("rev-parse", "HEAD", cwd=tree)
        outcome = check(context, {}, {})
        path = Path(outcome.values.get("ReportPath", ""))
        report("отчет агента скрипт пишет в каталог сессий с меткой SHA головы после его коммита",
               (outcome.variant, outcome.values.get("ReportLines")) == ("answer", "1") and before != context.head and path.is_file()
               and f'"SHA": "{context.head}"' in path.read_text(encoding="utf-8"), str(outcome))
        args = SimpleNamespace(answer=["1: принято"])
        report("ответ не по форме строки отклонен", not accepted(lambda: facts_change.answer(context, None, args, head=context.head)))
        args.answer = ["1: оставлено"]
        report("ответ на строку с правкой принят", accepted(lambda: facts_change.answer(context, None, args, head=context.head)))
        report("без зеленой сборки шаг не закрыт", check(context, {}, {}).variant == "build")
        facts["build"] = {"head": context.head, "ok": True}
        report("с ответом на каждую строку и зеленой сборкой шаг закрыт", check(context, {}, {}) is None)
        numbers = agent_results.classes(facts_change.self_check_points(context))
        (work / "result.md").write_text("\n".join([f"- {numbers[0]}: находка: тело PR без адреса замены"]
                                                  + [f"- {number}: нет: дифф пункта не касается" for number in numbers[1:]]), encoding="utf-8")
        facts_change.edit_agent(context, SimpleNamespace(key="simplification/self-check"), None, head=context.head)
        reported = git("rev-parse", "HEAD", cwd=tree)
        git("-c", f"core.hooksPath={tree / 'none'}", "commit", "-q", "--allow-empty", "-m", "fix: самопроверка", cwd=tree)
        context.head = git("rev-parse", "HEAD", cwd=tree)
        args.answer = [f"{numbers[0]}: исправлено: {reported[:12]}"]
        stale = accepted(lambda: facts_change.answer(context, None, args, head=context.head))
        args.answer = [f"{numbers[0]}: исправлено: {context.head[:12]}"]
        report("находку самопроверки закрывает ответ с коммитом после отчета, а не коммит до него",
               not stale and facts_change.edited("self-check")(context, {}, {}).variant == "answer"
               and accepted(lambda: facts_change.answer(context, None, args, head=context.head))
               and facts_change.edited("self-check")(context, {}, {}).variant == "build")
        form, _ = skeleton("ChangeBody")
        source = work / "body.md"
        source.write_text(filled(form), encoding="utf-8")
        done = subprocess.run([sys.executable, str(tree / ".harness/kit/scripts/text_templates.py"), "render", "change/description",
                               "--set-file", f"ChangeBody={source}"], cwd=tree, capture_output=True, text=True, encoding="utf-8")
        described = Path(done.stdout.strip()).read_text(encoding="utf-8") if done.returncode == 0 else done.stderr
        report("описание PR берет отчеты скрипта с ответами основного агента", "общий хелпер вместо копии\n  - оставлено" in described
               and "тело PR без адреса замены\n  - исправлено" in described, described)
    finally:
        git("worktree", "remove", "--force", str(tree))


def accepted(call) -> bool:
    try:
        call()
    except RuntimeError:
        return False
    return True


def main() -> int:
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
