#!/usr/bin/env python3
"""Ожидание удаленного круга замечает его провал.

Упавший круг ставит запросу метку провала и оставляет заметку стража с причинами по проходам. Шаг ревью
конвейера, который ждет круг, по ним сразу называет причину и не ждет конца срока ожидания.

    python3 .harness/tests/review-wait.py
"""

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / ".harness" / "kit" / "scripts"))
import script_paths  # noqa: E402,F401
import facts_review  # noqa: E402
import text_data  # noqa: E402
import text_templates  # noqa: E402
from ci_common import forge  # noqa: E402

failed = 0
checked = 0


def report(name: str, want, got) -> None:
    global failed, checked
    checked += 1
    if want == got:
        return
    failed += 1
    print(f"  FAIL  {name}\n        ждали: {want}\n        было:  {got}", file=sys.stderr)


HEAD = "a" * 40
REASONS = "- Проход code: задание review получило дерево запроса, но сессия агента завершилась ошибкой до вердикта"
guard = (text_templates.render("comment/review-guard", {"ReviewReasons": REASONS, "ReviewMode": "CI", "ReviewWorkflow": "-",
                                                        "SHA": HEAD})
         + "\n\n" + text_data.mark("comment/review-guard", {"Reasons": "1", "SHA": HEAD}))


def failure(labels: tuple[str, ...], body: str, created: str, since: str = "2026-12-16T10:00:00Z", member: bool = True) -> str:
    forge.notes = lambda number: [forge.Note(id="1", author="bot", member=member, created=created, body=body)]
    context = SimpleNamespace(pull=SimpleNamespace(number=6, labels=labels))
    return facts_review.round_failure(context, HEAD, facts_review.moment(since))


label = forge.review_label("failed")
print("review-wait.py - провал удаленного круга:")
report("метка провала и заметка стража - причина по проходам", REASONS[2:],
       failure((label,), guard, "2026-12-16T10:05:00Z"))
report("без метки провала круг еще идет", "", failure((), guard, "2026-12-16T10:05:00Z"))
report("заметка прежнего круга не в счет", "", failure((label,), guard, "2026-12-16T09:00:00Z"))
report("заметка другой головы не в счет", "", failure((label,), guard.replace(HEAD, "b" * 40), "2026-12-16T10:05:00Z"))
report("заметка постороннего не в счет", "", failure((label,), guard, "2026-12-16T10:05:00Z", member=False))

print()
if failed:
    print(f"review-wait: провалено {failed} из {checked}", file=sys.stderr)
    sys.exit(1)
print(f"review-wait: {checked} проверок пройдено")
