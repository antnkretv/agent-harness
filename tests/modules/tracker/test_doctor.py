"""Doctor checks of the tracker module."""

import pytest

from tests.conftest import write_extension

FAKE = {"id": "tracker.fake", "implements": "tracker", "run": "ext.py", "actions": ["find"]}


@pytest.fixture
def tracker(project):
    """Project with a tracker that finds no issues."""
    write_extension(project.fake("tracker.fake"), FAKE)
    project.reply("tracker.fake", "find", {"status": "success", "data": {"issues": []}})
    project.config({"tracker": {"path": str(project.fake("tracker.fake"))}})
    return project


def findings(project, check):
    return [line for line in project.ah("doctor").lines() if f"tracker/{check}" in line]


def test_tracker_that_does_not_answer_is_a_finding_with_the_cause(tracker):
    assert not findings(tracker, "reachable")
    tracker.reply("tracker.fake", "find", {"status": "error", "cause": "401 bad token"})
    [line] = findings(tracker, "reachable")
    assert "401 bad token" in line


def test_module_without_find_has_nothing_to_reach(tracker):
    tracker.manifest("tracker.fake", actions=["comment"])
    assert not findings(tracker, "reachable")
    tracker.config({"tracker": {"title": "${Summary}"}})
    assert not findings(tracker, "reachable")


def test_title_variable_the_contract_lacks_is_a_finding(tracker):
    tracker.config({"tracker": {"title": "[${Type}][${Priority}] ${Area}: ${Summary}"}})
    assert not findings(tracker, "title-vars")
    tracker.config({"tracker": {"title": "${Scope}: ${Summary}"}})
    [line] = findings(tracker, "title-vars")
    assert "Scope" in line
