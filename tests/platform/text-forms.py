#!/usr/bin/env python3
"""Правило чеклиста описания PR в команде render установленного дерева.

Заготовка описания PR, из которой удалены пункты чеклиста вне набора типов
изменения, проходит; оставленный неотмеченным пункт без причины render отклоняет.

    python3 .harness/tests/text-forms.py
"""

from __future__ import annotations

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


def accepted(fact, context) -> bool:
    try:
        fact(context)
    except RuntimeError:
        return False
    return True


def report_cases(work: Path) -> None:
    import agent_results
    import facts_change
    import generated_sources
    import text_templates

    blank, refusal = skeleton("SimplifyReport")
    source = work / "simplify.md"
    source.write_text(blank.replace(FILL, "- `kept.py`: правок нет"), encoding="utf-8")
    done = text("render", "report/simplify", "--set-file", f"SimplifyReport={source}")
    head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True).stdout.strip()
    path, body = text_templates.head_report(str(ROOT), "report/simplify", head)
    report("отчет упрощения найден для текущей головы", done.returncode == 0 and path == done.stdout.strip(), refusal or done.stderr)
    report("отчет называет непокрытый файл списка", text_templates.uncovered(body, ["kept.py", "missed.py"]) == ["missed.py"], body)
    skill = (ROOT / ".agents/skills/ah-code-simplifier/SKILL.md").read_text(encoding="utf-8")
    angles = [line[4:].strip() for line in skill.splitlines() if line.startswith("### ")]
    changed = SimpleNamespace(path=ROOT, head=head, data={"base": "HEAD"})
    files = ["kept.py", *generated_sources.authored_files("HEAD", ROOT)]
    for kept, label in ((angles[1:], "упрощение без строки одного из четырех агентов отклонено"),
                        (angles, "упрощение со строкой каждого агента и файла принято")):
        lines = [f"- {angle}: находок нет" for angle in kept] + [f"- `{path}`: правок нет" for path in files]
        source.write_text(blank.replace(FILL, "\n".join(lines)), encoding="utf-8")
        text("render", "report/simplify", "--set-file", f"SimplifyReport={source}")
        report(label, len(angles) == 4 and accepted(facts_change.simplified, changed) == (kept == angles), str(angles))
    checked_form, _ = skeleton("SelfCheckReport")
    numbers = agent_results.classes((ROOT / ".harness/kit/prompts/steps/simplification/self-check.md").read_text(encoding="utf-8"))
    for kept, label in ((numbers[:-1], "самопроверка без строки на пункт self-check.md отклонена"),
                        (numbers, "самопроверка со строкой на каждый пункт self-check.md принята")):
        source.write_text(checked_form.replace(FILL, "\n".join(f"- {number}: нет находок" for number in kept)), encoding="utf-8")
        text("render", "report/self-check", "--set-file", f"SelfCheckReport={source}")
        report(label, accepted(facts_change.self_checked, changed) == (kept == numbers), str(numbers))
    form, _ = skeleton("ChangeBody")
    source.write_text(filled(form), encoding="utf-8")
    done = text("render", "change/description", "--set-file", f"ChangeBody={source}")
    described = Path(done.stdout.strip()).read_text(encoding="utf-8") if done.returncode == 0 else done.stderr
    report("описание PR берет отчеты текущей головы и метку ее SHA", "- `kept.py`: правок нет" in described and "- 1: нет находок" in described
           and f'"SHA": "{head}"' in described, described)


def main() -> int:
    with tempfile.TemporaryDirectory() as folder:
        checklist_cases(Path(folder))
        report_cases(Path(folder))
    if failed:
        print(f"text-forms: провалено {failed} из {checked}", file=sys.stderr)
        return 1
    print(f"text-forms: {checked} проверок пройдено")
    return 0


if __name__ == "__main__":
    sys.exit(main())
