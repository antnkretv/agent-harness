#!/usr/bin/env python3
"""Трекер GitLab Issues глазами комплекта: задачи, ссылки MR, заметки и события.

Трекер работает через API проекта площадки тем же токеном. Ответ площадки здесь дает заглушка.

    python3 .harness/tests/gitlab-issues.py
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path

LIB = Path(__file__).resolve().parents[2] / ".harness" / "kit" / "lib"
if not (LIB / "gitlab_adapter.py").is_file():
    print("gitlab-issues: SKIP - адаптер GitLab не установлен")
    sys.exit(0)
sys.path.insert(0, str(LIB))
import gitlab_adapter  # noqa: E402
import tracker  # noqa: E402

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


ISSUE = {"iid": 7, "title": "Вход", "description": "Строка\\\nдальше", "web_url": "https://gitlab.example.com/group/project/-/issues/7",
         "labels": ["feat"], "created_at": "2026-12-01T10:00:00.000Z", "state": "opened",
         "assignees": [{"username": "dev", "id": 4}], "author": {"username": "owner"}}
NOTES = [{"id": 1, "author": {"username": "dev"}, "created_at": "2026-12-01T11:00:00.000Z", "body": "раньше"},
         {"id": 2, "author": {"username": "bot", "bot": True}, "created_at": "2026-12-02T11:00:00.000Z", "body": "позже"},
         {"id": 3, "author": {"username": "owner"}, "created_at": "2026-12-02T12:00:00.000Z", "body": "added label", "system": True}]
sent: list[tuple[str, str, object]] = []


def api(method: str, path: str, payload=None, ok=(200,), raw=False):
    sent.append((method, path, payload))
    resource = path.partition("?")[0]
    first = "&page=1" in path or "page=" not in path
    if resource == "issues/7" and method == "GET":
        return ISSUE
    if resource == "issues/7/notes" and method == "GET":
        return NOTES if first else []
    if resource == "merge_requests/12/closes_issues":
        return [{"iid": 7, "project_id": 1}, {"iid": 8, "project_id": 2}] if first else []
    if resource == "issues" and method == "GET":
        return [ISSUE] if first else []
    if resource == "issues/9":
        raise forge.ForgeError("403", 403)
    if method == "GET" and resource.startswith("issues/"):
        raise forge.ForgeError("404", 404)
    return ISSUE if method in ("POST", "PUT") and resource in ("issues", "issues/7") else {}


code = gitlab_adapter.GitLabForge({"project": "group/project", "url": "https://gitlab.example.com"})
code.project = {"id": 1}
code._request = api
code._call = lambda method, resource, *rest, **options: {"id": 5, "username": "bot"}
gitlab_adapter.forge.active = lambda: code
issues = gitlab_adapter.GitLabIssues({})

print("gitlab-issues.py - трекер GitLab Issues:")
found = issues.issue("7")
report("задача читается с исполнителями и мягкими переносами", ("7", True, ("dev",), "Строка\nдальше"),
       (found.key, found.open, found.assignees, found.body))
report("нет задачи - None", None, issues.issue("99"))
try:
    issues.issue("9")
    report("отказ площадки - ошибка трекера", 403, None)
except tracker.TrackerError as error:
    report("отказ площадки - ошибка трекера", 403, error.status)
report("ссылки MR: свои закрывающие и упоминания", [("7", True), ("8", False)],
       [(item.number, item.closing) for item in issues.references("Closes #7, refs group/project#8, fixes other/x#9")])
report("заметки после отметки времени без системных", ["2"], [note.id for note in issues.issue_notes("7", "2026-12-02T00:00:00Z")])
code.change_body = lambda number: "Closes: #3\n"
report("MR закрывает задачи из ответа площадки и из описания", {"7", "3"}, issues.closing_issues({12}))
report("открытые и закрытые задачи метки", ["7", "7"], [issue.key for issue in issues.find_issues("feat", open_only=False)])
sent.clear()
issues.create_issue("Вход", "текст", ["feat", "agent"])
issues.comment_issue("7", "готово")
issues.assign("7")
issues.update_issue("7", "новое", reopen=True)
report("заведение, заметка, назначение к прежним и переоткрытие идут в API задачи",
       [("POST", "issues", {"title": "Вход", "description": "текст", "labels": "feat,agent"}),
        ("POST", "issues/7/notes", {"body": "готово"}), ("GET", "issues/7", None),
        ("PUT", "issues/7", {"assignee_ids": [4, 5]}),
        ("PUT", "issues/7", {"description": "новое", "state_event": "reopen"})], sent)
code._call = lambda *args, **options: (_ for _ in ()).throw(forge.ForgeUnavailable("нет токена"))
try:
    issues.assign("7")
    report("назначение без токена - трекер недоступен", True, False)
except tracker.TrackerUnavailable:
    report("назначение без токена - трекер недоступен", True, True)

hook = {"object_kind": "note", "user": {"username": "owner", "id": 3},
        "object_attributes": {"id": 40, "noteable_type": "Issue", "note": "вопрос", "created_at": "2026-12-03 10:00:00 UTC"},
        "issue": {"iid": 7}}
with tempfile.TemporaryDirectory() as folder:
    payload = os.path.join(folder, "hook.json")
    with open(payload, "w", encoding="utf-8") as handle:
        json.dump(hook, handle)
    os.environ["TRIGGER_PAYLOAD"] = payload
    gitlab_adapter.module_paths = lambda: ["git/gitlab", "tracker/gitlab-issues"]
    event = code._hook_event()
    report("заметка в задаче - событие задачи", ("note", "issue", 7), (event.kind, event.target, event.number) if event else None)
    gitlab_adapter.module_paths = lambda: ["git/gitlab", "tracker/jira"]
    report("с другим трекером заметка в задаче GitLab не событие", None, code._hook_event())

print()
if failed:
    print(f"gitlab-issues: провалено {failed} из {checked}", file=sys.stderr)
    sys.exit(1)
print(f"gitlab-issues: {checked} проверок пройдено")
