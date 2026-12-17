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


class Workspace:
    def __init__(self, path: str):
        self.path = path

    def find(self, issue: str) -> str:
        return "feature/7-login" if pipeline_code is not None else ""

    def read(self, branch: str) -> dict:
        return {"path": self.path}

    def validate(self, path: Path) -> None:
        pass


pipeline_code: int | None = None
agent_event.Workspace = Workspace
agent_event.pipeline.agent_session = lambda entry, values: ({"kind": "claude-code", "model": "probe", "effort": "",
                                                              "allowed_tools": "", "disallowed_tools": ""}, "промпт")
agent_event.subprocess = types.SimpleNamespace(STDOUT=subprocess.STDOUT,
                                               run=lambda *args, **options: types.SimpleNamespace(returncode=pipeline_code))


bodies: list[str] = []


def session(target: str, kind: str) -> list[tuple[str, str]]:
    posted: list[tuple[str, str]] = []
    bodies.clear()
    forge.event = lambda: forge.Event(kind=kind, target=target, number=7, author="author", member=True, bot=False,
                                      body="@agent сделай", labels=(), sha="", run="", id="1")
    forge.change = lambda number: None
    forge.comment = lambda number, body, marker="", last=False: posted.append((f"change {number}", body))
    tracker.comment_issue = lambda key, body: posted.append((f"issue {key}", body))
    with tempfile.TemporaryDirectory() as folder, contextlib.redirect_stdout(io.StringIO()):
        args = agent_event.argparse.Namespace(workdir=os.path.join(folder, "work"), log=os.path.join(folder, "log.jsonl"),
                                              reviewer="")
        subprocess.run(["git", "init", "-q", args.workdir], check=True)
        agent_event.command_session(args)
    bodies.extend(body for _, body in posted)
    return [(where, agent_event.msg("event_pipeline_failed") in body) for where, body in posted]


os.environ.pop("CI", None)
print("agent-failure.py - заметка о сбое агента:")
report("запрос недоступен - заметка о сбое в запросе", [("change 7", True)], session("change", "comment"))
report("копия задачи не найдена - заметка о сбое в задаче", [("issue 7", True)], session("issue", "issue"))
pipeline_code = 1
report("конвейер агента упал - заметка о сбое в задаче", [("issue 7", True)], session("issue", "issue"))
for pipeline_code in (0, agent_event.UNCHECKED):
    report(f"конвейер агента вышел с {pipeline_code} - заметки нет", [], session("issue", "issue"))

provider = agent_event.agent_provider
secrets = provider.required("claude-code")
saved = {name: os.environ.pop(name, None) for name in (*secrets, "CI")}
os.environ["CI"] = "true"
pipeline_code = 0
posted_reason = provider.auth_problem(os.environ, "claude-code")
report("без входа в CI конвейер не запускается, заметка называет причину и секреты", [("issue 7", True, True)],
       [(where, ok, posted_reason in body) for (where, ok), body in zip(session("issue", "issue"), bodies)])
for name, value in saved.items():
    os.environ.pop(name, None)
    if value is not None:
        os.environ[name] = value

review_round = importlib.import_module("review_round")
from session_results import failure_reason  # noqa: E402
with tempfile.TemporaryDirectory() as folder:
    plan = os.path.join(folder, "plan.json")
    with open(review_round.deferred_result(plan, "code"), "w", encoding="utf-8") as handle:
        handle.write(json.dumps({"type": "result", "is_error": True, "result": posted_reason}) + "\n")
    why = review_round.why_missing({"id": "code", "job": "review", "run": True}, {"review": "failure"},
                                   {"failure_stage_code": "action"}, failure_reason(review_round.deferred_result(plan, "code")))
    report("заметка круга называет причину остановки сессии", True, bool(posted_reason) and why.endswith(posted_reason))
    report("разметка в причине не ломает маркеры заметки", False,
           "<!--" in review_round.why_missing({"id": "code", "job": "review", "run": True}, {}, {"failure_stage_code": "action"},
                                              "сбой <!-- harness-text: {} -->"))

print()
if failed:
    print(f"agent-failure: провалено {failed} из {checked}", file=sys.stderr)
    sys.exit(1)
print(f"agent-failure: {checked} проверок пройдено")
