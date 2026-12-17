#!/usr/bin/env python3
"""Сбой агента задач виден автору обращения.

Сессия агента, которая остановилась с отказом, оставляет заметку в запросе или задаче события:
без нее автор обращения не узнает, что агент не справился.

    python3 .harness/tests/agent-failure.py
"""

from __future__ import annotations

import contextlib
import importlib
import importlib.util
import json
import io
import os
import subprocess
import sys
import tempfile
import types
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / ".harness" / "kit" / "scripts" / "agent" / "agent-event.py"
if not SCRIPT.is_file():
    print("agent-failure: SKIP - агент задач не установлен")
    sys.exit(0)
spec = importlib.util.spec_from_file_location("agent_event", SCRIPT)
agent_event = importlib.util.module_from_spec(spec)
spec.loader.exec_module(agent_event)
forge, tracker = agent_event.forge, agent_event.tracker

failed = 0
checked = 0


def report(name: str, want, got) -> None:
    global failed, checked
    checked += 1
    if want == got:
        return
    failed += 1
    print(f"  FAIL  {name}\n        ждали: {want}\n        было:  {got}", file=sys.stderr)


def session(target: str, kind: str, code: int | None) -> list[tuple[str, bool, str]]:
    class Workspace:
        def __init__(self, path: str):
            self.path = path

        def find(self, issue: str) -> str:
            return "feature/7-login" if code is not None else ""

        def read(self, branch: str) -> dict:
            return {"path": self.path}

        def validate(self, path: Path) -> None:
            pass

    posted: list[tuple[str, str]] = []
    runner = types.SimpleNamespace(STDOUT=subprocess.STDOUT, run=lambda *args, **options: types.SimpleNamespace(returncode=code))
    with contextlib.ExitStack() as stack, tempfile.TemporaryDirectory() as folder:
        for owner, name, value in (
                (agent_event, "Workspace", Workspace),
                (agent_event, "subprocess", runner),
                (agent_event.pipeline, "agent_session", lambda entry, values: (
                    {"kind": "claude-code", "model": "probe", "effort": "", "allowed_tools": "", "disallowed_tools": ""}, "промпт")),
                (forge, "event", lambda: forge.Event(kind=kind, target=target, number=7, author="author", member=True, bot=False,
                                                     body="@agent сделай", labels=(), sha="", run="", id="1")),
                (forge, "change", lambda number: None),
                (forge, "comment", lambda number, body, marker="", last=False: posted.append((f"change {number}", body))),
                (tracker, "comment_issue", lambda key, body: posted.append((f"issue {key}", body)))):
            stack.enter_context(mock.patch.object(owner, name, value))
        stack.enter_context(contextlib.redirect_stdout(io.StringIO()))
        args = agent_event.argparse.Namespace(workdir=os.path.join(folder, "work"), log=os.path.join(folder, "log.jsonl"),
                                              reviewer="")
        subprocess.run(["git", "init", "-q", args.workdir], check=True)
        agent_event.command_session(args)
    return [(where, agent_event.msg("event_pipeline_failed") in body, body) for where, body in posted]


def noted(target: str, kind: str, code: int | None) -> list[tuple[str, bool]]:
    return [(where, marked) for where, marked, _ in session(target, kind, code)]


print("agent-failure.py - заметка о сбое агента:")
with mock.patch.dict(os.environ):
    os.environ.pop("CI", None)
    report("запрос недоступен - заметка о сбое в запросе", [("change 7", True)], noted("change", "comment", None))
    report("копия задачи не найдена - заметка о сбое в задаче", [("issue 7", True)], noted("issue", "issue", None))
    report("конвейер агента упал - заметка о сбое в задаче", [("issue 7", True)], noted("issue", "issue", 1))
    for code in (0, agent_event.UNCHECKED):
        report(f"конвейер агента вышел с {code} - заметки нет", [], noted("issue", "issue", code))

provider = agent_event.agent_provider
with mock.patch.dict(os.environ):
    for name in provider.required("claude-code"):
        os.environ.pop(name, None)
    os.environ["CI"] = "true"
    reason = provider.auth_problem(os.environ, "claude-code")
    report("без входа в CI конвейер не запускается, заметка называет причину и секреты", [("issue 7", True, True)],
           [(where, marked, bool(reason) and reason in body) for where, marked, body in session("issue", "issue", 0)])

review_round = importlib.import_module("review_round")
from session_results import failure_reason  # noqa: E402
with tempfile.TemporaryDirectory() as folder:
    reason = "Не выполнен вход в CLI агента"
    plan = os.path.join(folder, "plan.json")
    with open(review_round.deferred_result(plan, "code"), "w", encoding="utf-8") as handle:
        handle.write(json.dumps({"type": "result", "is_error": True, "result": reason}) + "\n")
    why = review_round.why_missing({"id": "code", "job": "review", "run": True}, {"review": "failure"},
                                   {"failure_stage_code": "action"}, failure_reason(review_round.deferred_result(plan, "code")))
    report("заметка круга называет причину остановки сессии", True, why.endswith(reason))
report("разметка в причине не ломает маркеры заметки", False,
       "<!--" in review_round.why_missing({"id": "code", "job": "review", "run": True}, {}, {"failure_stage_code": "action"},
                                          "сбой <!-- harness-text: {} -->"))

print()
if failed:
    print(f"agent-failure: провалено {failed} из {checked}", file=sys.stderr)
    sys.exit(1)
print(f"agent-failure: {checked} проверок пройдено")
