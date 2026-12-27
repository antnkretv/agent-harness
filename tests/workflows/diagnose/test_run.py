"""Runs of the diagnose workflow on stubs of the modules."""

from datetime import datetime, timedelta, timezone
from typing import Any, ClassVar

import pytest

from engine.api import journal
from tests.workflows.conftest import WorkflowProject

ALERT = {"alert": "HighLoad/-", "fingerprint": "f1", "labels": {"alertname": "HighLoad"}, "annotations": {},
         "startsAt": "2026-12-27T10:00:00Z", "status": "firing"}
RUN = ("run", "diagnose", "--environment", "prod")
ISSUE = {"key": "9", "url": "https://x/9", "title": "HighLoad", "body": "It fired", "status": "open", "labels": [], "assignees": [],
         "comments": [{"id": "1", "author": "ah", "body": "The cache was off", "fromHuman": False}]}
EVIDENCE = {"server": "metrics", "query": "load", "result": "92%"}


class DiagnoseProject(WorkflowProject):
    """Project whose diagnose runs go from an alert to a comment in its issue."""

    REPORTS: ClassVar[dict[str, dict[str, Any]]] = {
        "diagnose": {"data": {"diagnosis": "The cache is off", "evidence": [EVIDENCE], "fix": True}}}

    # Так пишет в журнал прокси сервера, который зовет агент.
    def called(self, server: str, allowed: bool = True) -> None:
        """Writes down a call of a telemetry server by the agent."""
        journal.emit("tools/mcp.called", {"server": server, "tool": "query", "role": "reviewer", "allowed": allowed})


@pytest.fixture
def alerted(in_project) -> DiagnoseProject:
    """Project with a fired alert and its issue."""
    found = DiagnoseProject(in_project.root, in_project.machine)
    found.stub_gates("git", "agents")
    issue = {"issue": {"key": "9"}, "created": True, "reopened": False}
    found.config({
        "tracker": found.connect("tracker", {"find-or-create": issue, "get-issue": ISSUE, "get-data": {"data": {}}, "set-data": {}, "comment": {"id": "1", "url": "https://x/9#1"}}),
        "observability": found.connect("observability", {"alerts": {"alerts": [ALERT]}}),
        "cicd": found.connect("cicd", {"dispatch": {"jobs": ["https://x/job"]}}),
        "tools": {"metrics": {"kind": "mcp", "run": "true"}}})
    found.commit("modules")
    return found


def test_without_a_key_every_alert_gets_a_job(alerted):
    alerted.tell(*RUN)
    [job] = alerted.given("cicd.dispatch")
    assert job == {"workflow": "diagnose", "items": [ALERT], "inputs": {"environment": "prod"}}
    assert not alerted.went("tracker.find-or-create", "diagnose")
    assert alerted.events("engine/run.finished")


def test_diagnosis_by_telemetry_goes_to_the_issue_and_asks_for_a_fix(alerted):
    alerted.tell(*RUN, "--alert", "HighLoad")
    assert alerted.given("diagnose")[0]["issue"] == ISSUE
    alerted.called("logs")
    alerted.called("metrics", allowed=False)
    alerted.refused("diagnose", "diagnose.diagnose/queries-traced", "metrics")
    alerted.refused("diagnose", "diagnose.diagnose/queries-traced", "evidence", evidence=[])
    alerted.called("metrics")
    alerted.work("diagnose")
    [comment], [kept] = alerted.given("tracker.comment"), alerted.given("tracker.set-data")
    assert (comment["key"], comment["slots"]["diagnosis"]) == ("9", "The cache is off")
    assert kept["data"]["count"] == 1
    assert alerted.data("diagnose.record/fix.requested") == [{"alert": "HighLoad", "issue": "9", "link": "Refs"}]
    assert alerted.data("diagnose.record/finished") == [{"alert": "HighLoad", "issue": "9", "fix": True}]


def ago(**delta: int) -> str:
    return (datetime.now(timezone.utc) - timedelta(**delta)).isoformat(timespec="milliseconds").replace("+00:00", "Z")


@pytest.mark.parametrize("count, last, goes", [(3, {"days": 9}, False), (1, {"minutes": 5}, False), (1, {"days": 2}, True)],
                         ids=["limit", "pause", "due"])
def test_key_is_diagnosed_again_after_the_pause_within_the_limit(alerted, count, last, goes):
    alerted.reply("tracker.fake", "get-data", {"status": "success", "data": {"data": {"count": count, "lastAt": ago(**last)}}})
    alerted.tell(*RUN, "--alert", "HighLoad")
    assert bool(alerted.went("diagnose")) == goes
    assert bool(alerted.events("engine/run.finished")) != goes
