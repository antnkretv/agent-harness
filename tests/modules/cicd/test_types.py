"""Rows of the triggers setting of the cicd module."""

import pytest


def findings(project, row):
    project.config({"cicd": {"use": "github-actions", "triggers": {"row": row}}})
    return [line for line in project.ah("doctor").lines() if "triggers" in line]


@pytest.mark.parametrize("row", [
    {"on": "label", "label": "run-review", "workflow": "issue-dev", "stage": "review", "with": {"review": "local"}},
    {"on": "mention", "workflow": "issue-dev", "skip": ["plan-accept", "review"]},
    {"on": "event", "event": "release.checks/fix.requested", "workflow": "issue-dev"},
    {"on": "event", "event": "diagnose.record/fix.requested", "workflow": "issue-dev", "with": {"merge": "human"}},
])
def test_row_names_a_stage_skipped_places_or_an_event(project, row):
    assert not findings(project, row)


@pytest.mark.parametrize("row", [
    {"on": "event", "workflow": "issue-dev"},
    {"on": "label", "label": "go", "event": "release.checks/fix.requested"},
    {"on": "mention", "skip": "review"},
    {"on": "mention", "stage": ["review"]},
])
def test_row_outside_its_type_is_finding(project, row):
    assert findings(project, row)
