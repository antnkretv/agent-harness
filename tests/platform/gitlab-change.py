#!/usr/bin/env python3
"""Запрос GitLab глазами конвейера: номер в коммите мержа.

Номер запроса в сообщении коммита - единственный вход закрытия задач после мержа.
Таблица держит разбор коммита слияния и squash GitLab.

    python3 .harness/tests/gitlab-change.py
"""

from __future__ import annotations

import sys
from pathlib import Path

LIB = Path(__file__).resolve().parents[2] / ".harness" / "kit" / "lib"
if not (LIB / "gitlab_adapter.py").is_file():
    print("gitlab-change: SKIP - адаптер GitLab не установлен")
    sys.exit(0)
sys.path.insert(0, str(LIB))
import gitlab_adapter  # noqa: E402

failed = 0
checked = 0


def report(name: str, want, got) -> None:
    global failed, checked
    checked += 1
    if want == got:
        return
    failed += 1
    print(f"  FAIL  {name}\n        ждали: {want}\n        было:  {got}", file=sys.stderr)


print("gitlab-change.py - запрос GitLab в коммите:")
adapter = gitlab_adapter.GitLabForge({"project": "group/project", "url": "https://gitlab.example.com"})
MERGE = "Merge branch 'feature/FLX-1-login' into 'develop'\n\nВход по паролю\n\nCloses FLX-1\n\nSee merge request group/project!12\n"
report("коммит слияния называет запрос строкой See merge request", 12, adapter.change_in_message(MERGE))
report("squash называет запрос в конце заголовка", 13, adapter.change_in_message("feat: вход по паролю (!13)\n"))
report("запрос чужого проекта не берется", None,
       adapter.change_in_message(MERGE.replace("group/project!12", "group/other!12")))
report("squash по шаблону %{title} номера не несет", None, adapter.change_in_message("feat: вход по паролю\n"))


print()
if failed:
    print(f"gitlab-change: провалено {failed} из {checked}", file=sys.stderr)
    sys.exit(1)
print(f"gitlab-change: {checked} проверок пройдено")
