#!/usr/bin/env python3
"""Разбор алертов на GitLab глазами адаптера площадки.

Отбор идет по расписанию, которое заводит forge-setup, и записывает в issue прогон, который ведет разбор, а задания разбора идут дочерним конвейером: прогон
разбора - родительский конвейер отбора. Занятость прогона и готовность PR разбора адаптер читает у площадки,
ответ которой здесь дает заглушка.

    python3 .harness/tests/gitlab-alerts.py
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

LIB = Path(__file__).resolve().parents[2] / ".harness" / "kit" / "lib"
if not (LIB / "gitlab_adapter.py").is_file():
    print("gitlab-alerts: SKIP - адаптер GitLab не установлен")
    sys.exit(0)
sys.path.insert(0, str(LIB))
import gitlab_adapter  # noqa: E402

forge = gitlab_adapter.forge
failed = 0
checked = 0


def report(name: str, want, got) -> None:
    global failed, checked
    checked += 1
    if want == got:
        return
    failed += 1
    print(f"  FAIL  {name}\n        ждали: {want}\n        было:  {got}", file=sys.stderr)


code = gitlab_adapter.GitLabForge({"project": "group/project", "url": "https://gitlab.example.com"})
os.environ.update({"CI_PIPELINE_ID": "900", "CI_PIPELINE_URL": "https://gitlab.example.com/group/project/-/pipelines/900"})
os.environ.pop("HARNESS_PARENT_PIPELINE", None)

print("gitlab-alerts.py - разбор алертов на GitLab:")
report("отбор ведет свой конвейер", ("900", "https://gitlab.example.com/group/project/-/pipelines/900"), (code.run_id(), code.run_url()))
os.environ["HARNESS_PARENT_PIPELINE"] = "800"
report("разбор в дочернем конвейере ведет конвейер отбора", ("800", "https://gitlab.example.com/group/project/-/pipelines/800"),
       (code.run_id(), code.run_url()))


def pipeline(method: str, path: str, *rest, **options) -> dict:
    found = {"pipelines/1": "running", "pipelines/2": "success"}.get(path)
    if found is None:
        raise forge.ForgeError("404", 404)
    return {"status": found}


code._request = pipeline
report("прогон идет, закончен, удален", [False, True, True], [code.run_finished(run) for run in ("1", "2", "3")])

change = forge.Change(number=5, title="", body="", state="open", draft=False, labels=(), base="develop", head="fix/1-x",
                      head_sha="abc", fetch_ref="", author="bot", url="", files=None)
code.change = lambda number: change
code.user = "bot"
statuses: dict = {}
code.commit_results = lambda sha: statuses
report("без метки и статусов круга ревью не запрошено", False, code.review_requested(5, "abc"))
statuses["review/code"] = forge.Check("review/code", "pending", "", "someone", "status", "")
report("статус круга чужой учетной записи не в счет", False, code.review_requested(5, "abc"))
statuses["review/code"] = forge.Check("review/code", "pending", "https://example.com/x", "bot", "status", "")
report("статус круга не от конвейера проекта не в счет", False, code.review_requested(5, "abc"))
statuses["review/code"] = forge.Check("review/code", "pending", "https://gitlab.example.com/group/project/-/pipelines/7", "bot",
                                      "status", "")
report("статус круга своей учетной записи от конвейера проекта - ревью запрошено", (True, False),
       (code.review_requested(5, "abc"), code.review_requested(5, "def")))

sent: list = []
code = gitlab_adapter.GitLabForge({"project": "group/project", "url": "https://gitlab.example.com"})
code.trusted_branch = lambda event=None: "develop"
code.user = "bot"
code._request = lambda method, path, payload=None, ok=(200,), raw=False: sent.append((method, path, payload)) or {"id": 4}
schedules: list = []
code._pages = lambda path: schedules
report("расписание отбора заводится на базовой ветке с переменными разбора", ("bot", [
    ("POST", "pipeline_schedules", {"description": "harness-alerts", "ref": "develop", "cron": "*/10 * * * *", "active": True}),
    ("POST", "pipeline_schedules/4/variables", {"key": "HARNESS_PIPELINE", "value": "1"}),
    ("POST", "pipeline_schedules/4/variables", {"key": "HARNESS_ALERTS", "value": "1"})]), (code.ensure_alerts_schedule(), sent))
sent.clear()
schedules.append({"id": 4, "description": "harness-alerts"})
details = {"id": 4, "ref": "develop", "cron": "*/10 * * * *", "active": True, "owner": {"username": "owner"},
           "variables": [{"key": "HARNESS_PIPELINE"}, {"key": "HARNESS_ALERTS"}]}
code._request = lambda method, path, payload=None, ok=(200,), raw=False: sent.append((method, path, payload)) or details
report("заведенное расписание не дублируется", ("owner", [("GET", "pipeline_schedules/4", None)]),
       (code.ensure_alerts_schedule(), sent))
sent.clear()
details.update(active=False, variables=[{"key": "HARNESS_PIPELINE"}])
code.ensure_alerts_schedule()
report("выключенное расписание без переменной разбора чинится", [
    ("GET", "pipeline_schedules/4", None), ("PUT", "pipeline_schedules/4", {"ref": "develop", "cron": "*/10 * * * *", "active": True}),
    ("POST", "pipeline_schedules/4/variables", {"key": "HARNESS_ALERTS", "value": "1"})], sent)

print()
if failed:
    print(f"gitlab-alerts: провалено {failed} из {checked}", file=sys.stderr)
    sys.exit(1)
print(f"gitlab-alerts: {checked} проверок пройдено")
