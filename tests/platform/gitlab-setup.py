#!/usr/bin/env python3
"""Настройка GitLab: кто может поднять рабочий конвейер комплекта и от чьего имени идут конвейеры событий.

Конвейеры событий и работ несут переменные HARNESS_*. Их задает только роль не ниже минимальной роли
переменных проекта, поэтому и она, и роль учетной записи GITLAB_TOKEN должны быть maintainer или owner.

    python3 .harness/tests/gitlab-setup.py
"""

from __future__ import annotations

import sys
from pathlib import Path

LIB = Path(__file__).resolve().parents[2] / ".harness" / "kit" / "lib"
if not (LIB / "gitlab_adapter.py").is_file():
    print("gitlab-setup: SKIP - адаптер GitLab не установлен")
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


def problems(variables: str, level: int | None) -> int:
    adapter = gitlab_adapter.GitLabForge({"project": "group/project", "url": "https://gitlab.example.com"})
    adapter.project = {"ci_pipeline_variables_minimum_override_role": variables}
    adapter._call = lambda method, resource, *rest, **options: {"id": 5}

    def member(method: str, path: str, *rest, **options) -> dict:
        if level is None:
            raise gitlab_adapter.forge.ForgeError("404", 404)
        return {"access_level": level} if path == "members/all/5" else {}

    adapter._request = member
    return len(adapter.setup_problems())


print("gitlab-setup.py - роли переменных конвейера:")
report("токен Maintainer при роли переменных maintainer принят", 0, problems("maintainer", 40))
report("токен Developer не задает переменные конвейера", 1, problems("maintainer", 30))
report("роль Owner, унаследованная от группы, засчитывается", 0, problems("owner", 50))
report("токен вне участников проекта отклонен", 1, problems("maintainer", None))
report("роль переменных developer отклонена", 1, problems("developer", 40))
adapter = gitlab_adapter.GitLabForge({"project": "group/project", "url": "https://gitlab.example.com"})
adapter.project = {}
adapter._call = lambda method, resource, *rest, **options: {"id": 5}
adapter._request = lambda method, path, *rest, **options: {"access_level": 30}
report("непрочитанная роль переменных названа с нужной ролью", True,
       gitlab_adapter.msg("gitlab_role_unread") in adapter.setup_problems()[0])

adapter = gitlab_adapter.GitLabForge({"project": "group/project", "url": "https://gitlab.example.com"})
adapter.trusted_branch = lambda event=None: "develop"
adapter.project = {"id": 1}
adapter._pages = lambda path: {"triggers": [{"description": "harness-events", "token": "t" * 30, "owner": {"username": "owner"}}],
                               "hooks": []}[path]
adapter._request = lambda method, path, *rest, **options: {"id": 3}
report("вебхук событий называет владельца токена триггера", "owner", adapter.ensure_event_hook())
adapter._pages = lambda path: []
adapter.user = "runner"
report("новый токен триггера принадлежит учетной записи токена forge-setup", "runner", adapter.ensure_event_hook())

print()
if failed:
    print(f"gitlab-setup: провалено {failed} из {checked}", file=sys.stderr)
    sys.exit(1)
print(f"gitlab-setup: {checked} проверок пройдено")
