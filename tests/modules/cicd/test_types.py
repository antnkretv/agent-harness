"""Rows of the triggers setting of the cicd module."""


def findings(project, row):
    project.config({"cicd": {"use": "github-actions", "triggers": {"row": row}}})
    return [line for line in project.ah("doctor").lines() if "triggers" in line]


def test_row_outside_its_type_is_finding(project):
    assert findings(project, {"on": "event", "workflow": "issue-dev"})
