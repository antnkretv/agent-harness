"""The event action: jobs of triggers rows that wait for an event of the journal."""

import pytest

from tests.engine.conftest import EngineProject

NOTED = {"on": "event", "event": "t-note/noted", "workflow": "t-talk"}


@pytest.fixture
def noting(talk) -> EngineProject:
    """Project whose workflow t-note writes the event t-note/noted."""
    talk.workflow("t-note", {"main": [{"id": "tell", "uses": "emit", "with": {
        "type": "t-note/noted", "data": {"change": 12, "comment": "c1", "alert": "a1"}}}]},
        events={"noted": {"version": 1, "data": {"change": "int", "comment": "string", "alert": "string"}}})
    return talk


# Входа alert у t-talk нет.
def test_event_starts_a_job_of_its_row_with_its_data(noting):
    noting.configure({"row": {**NOTED, "skip": ["main"], "with": {"comment": "c2"}}, "other": {**NOTED, "event": "t-note/other"}})
    assert noting.ah("workflow", "run", "t-note").code == 0
    [asked] = noting.asked("cicd.fake", "dispatch")
    assert asked == {"workflow": "t-talk", "row": "row", "items": [{}], "inputs": {"change": "12", "comment": "c2"}}


def test_row_whose_job_did_not_start_does_not_stop_the_others(noting):
    noting.configure({"first": NOTED, "second": NOTED})
    noting.reply("cicd.fake", "dispatch", {"status": "error", "cause": "no permission"})
    result = noting.ah("workflow", "run", "t-note")
    assert result.code == 0 and "no permission" in result.err
    assert len(noting.asked("cicd.fake", "dispatch")) == 2
