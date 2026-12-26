"""notify.event: delivery of a journal event to the extensions the config names for it."""

import json
from typing import Any

import pytest

from tests.conftest import AGENTS_FAKE, Project, write_extension

EVENT = {"time": "2026-12-26T10:00:00.000Z", "run": "0b8e6c1e-6a52-4c1c-9d0f-2f6a4c1f7a11", "type": "engine/run.finished",
         "version": 1, "source": "local", "data": {}}
GIVEN = {"event": EVENT, "text": "Run finished"}


@pytest.fixture
def routed(project: Project) -> Project:
    """Project whose event goes to pager and mail, and another event only to chat."""
    names = ("pager", "mail", "chat")
    for name in names:
        write_extension(project.fake(f"notify.{name}"),
                        {"id": f"notify.{name}", "implements": "notify", "run": "ext.py", "actions": ["send"]})
        project.reply(f"notify.{name}", "send", {"status": "success", "data": {"target": f"{name}-1"}})
    project.manifest(AGENTS_FAKE["id"], requires=["notify.event"])
    project.config({"notify": {**{name: {"path": str(project.fake(f"notify.{name}"))} for name in names},
                               "engine/run.blocked": ["chat"], EVENT["type"]: ["pager", "mail"]}})
    return project


def told(project: Project, **event: Any) -> list[dict[str, Any]]:
    """Events notify.event answers with."""
    result = project.ah("call", "notify.event", input=json.dumps({**GIVEN, "event": {**EVENT, **event}}),
                        env={"AH_EXTENSION": AGENTS_FAKE["id"]})
    assert result.code == 0, result.err or result.out
    answer = json.loads(result.out)
    assert answer["status"] == "success"
    events: list[dict[str, Any]] = answer.get("events", [])
    return events


def sent(name: str) -> dict[str, Any]:
    return {"type": "notify/notify.sent",
            "data": {"event": EVENT["type"], "extension": f"notify.{name}", "target": f"{name}-1"}}


def test_event_goes_only_to_the_extensions_of_its_route(routed):
    assert told(routed) == [sent("pager"), sent("mail")]
    assert [request["input"] for request in routed.requests("notify.pager", "send")] == [GIVEN]


def test_failed_delivery_is_an_event_and_does_not_stop_the_others(routed):
    routed.reply("notify.pager", "send", {"status": "error", "cause": "no answer"})
    assert told(routed) == [{"type": "notify/notify.failed", "data": {
        "event": EVENT["type"], "extension": "notify.pager", "cause": "no answer"}}, sent("mail")]


def test_extension_without_a_place_for_the_message_is_skipped(routed):
    routed.reply("notify.pager", "send", {"status": "failure", "findings": []})
    assert told(routed) == [sent("mail")]


def test_event_without_a_route_is_not_delivered(routed):
    assert told(routed, type="engine/run.started") == []
