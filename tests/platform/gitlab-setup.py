#!/usr/bin/env python3
"""Настройка GitLab: кто может поднять рабочий конвейер комплекта.

Конвейеры событий и работ несут переменные HARNESS_*. Их задает только роль не ниже минимальной роли
переменных проекта, поэтому и она, и роль учетной записи GITLAB_TOKEN должны быть maintainer или owner.

    python3 .harness/tests/gitlab-setup.py
"""

from __future__ import annotations

import contextlib
import importlib.util
import io
import os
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
report("токен вне участников проекта отклонен", 1, problems("maintainer", None))
report("роль переменных developer отклонена", 1, problems("developer", 40))


def protecting(present: list[str], refuse: bool) -> tuple[gitlab_adapter.GitLabForge, list[str]]:
    adapter = gitlab_adapter.GitLabForge({"project": "group/project", "url": "https://gitlab.example.com"})
    adapter._pages = lambda resource, *rest: [{"name": name} for name in present] if resource == "protected_branches" else []
    posted = []

    def post(method: str, path: str, payload=None, *rest, **options) -> dict:
        posted.append(payload["name"])
        if refuse:
            raise gitlab_adapter.forge.ForgeError("403", 403)
        return {}

    adapter._request = post
    return adapter, posted


def protected(present: list[str], refuse: bool) -> tuple[tuple[list[str], list[str], dict[str, list[str]]], list[str]]:
    adapter, posted = protecting(present, refuse)
    return adapter.protect_releases(), posted


report("защита ставится только недостающим веткам gitflow", ((["hotfix/*"], [], {}), ["hotfix/*"]), protected(["release/*"], False))
report("узкий шаблон владельца release/1.* не ослабляется: release/* не ставится, пробел назван",
       ((["hotfix/*"], [], {"release/*": ["release/1.*"]}), ["hotfix/*"]), protected(["release/1.*"], False))
report("одиночная защищенная ветка hotfix/0.1.3 не ослабляется: hotfix/* не ставится, пробел назван",
       (([], [], {"hotfix/*": ["hotfix/0.1.3"]}), []), protected(["release/*", "hotfix/0.1.3"], False))
report("широкий шаблон владельца * покрывает обе ветки", (([], [], {}), []), protected(["*"], False))
report("без прав на защиту ветки названы владельцу", (([], ["release/*", "hotfix/*"], {}), ["release/*", "hotfix/*"]), protected([], True))
SETUP = LIB.parent / "scripts" / "release" / "forge-setup.py"
if SETUP.is_file():
    spec = importlib.util.spec_from_file_location("forge_setup", SETUP)
    setup = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(setup)
    setup.module_paths = lambda: [setup.RELEASES]
    said = []
    for present in (["release/*"], ["release/*", "hotfix/0.*"]):
        setup.forge, _ = protecting(present, False)
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            said.append((setup.protect_releases(), "hotfix/*" in out.getvalue(), "hotfix/0.*" in err.getvalue()))
    report("forge-setup называет поставленную защиту и пробел у узкой защиты владельца", [(0, True, False), (1, False, True)], said)
for name in ("GITLAB_TOKEN", "CI_JOB_TOKEN"):
    os.environ.pop(name, None)
os.environ.update(CI_COMMIT_REF_PROTECTED="false", CI_COMMIT_REF_NAME="release/1.2.0")
try:
    gitlab_adapter.GitLabForge({"project": "group/project", "url": "https://gitlab.example.com"})._token()
    said = ""
except gitlab_adapter.forge.ForgeUnavailable as error:
    said = str(error)
finally:
    for name in ("CI_COMMIT_REF_PROTECTED", "CI_COMMIT_REF_NAME"):
        os.environ.pop(name)
report("нехватка токена на незащищенной ветке называет ветку, а не settings.env", (True, False),
       ("release/1.2.0" in said, "settings.env" in said))

print()
if failed:
    print(f"gitlab-setup: провалено {failed} из {checked}", file=sys.stderr)
    sys.exit(1)
print(f"gitlab-setup: {checked} проверок пройдено")
