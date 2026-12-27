"""Fixtures of methodology extensions: detection and runs of issue-dev with a procedure."""

import json
import re

import pytest

from tests.workflows.issue_dev.conftest import REPORTS, issue

__all__ = ["issue"]


# ah call принимает вызов только от расширения, которое объявило действие.
@pytest.fixture
def detect(project):
    """Asks the connected methodology whether its product is there."""
    def ask(agent):
        project.manifest("git.fake", optional=["methodology.detect"])
        result = project.ah("call", "methodology.detect", input=json.dumps({"agent": agent, "procedure": "plan"}),
                            env={"AH_EXTENSION": "git.fake"})
        assert result.code == 0, result.err
        return json.loads(result.out)["data"]
    return ask


@pytest.fixture
def planned(issue):
    """Starts issue-dev with a methodology and returns the tasks of its plan and implement steps."""
    def run(name):
        issue.tell("run", "issue-dev", "--issue", "7", "--plan", name)
        plan = issue.said.out
        data = {key: value for key, value in REPORTS["plan"]["data"].items() if key != "review"}
        attempt = re.search(r"ah workflow report (\S+) --file", plan)[1]
        done = issue.report(attempt, paths=["notes.py"], data=data)
        assert done.code == 0, done.err or done.out
        return plan, done.out
    return run


@pytest.fixture
def unignored(project):
    """Asks doctor which files of a methodology of the personal layer get into git."""
    def ask(name, *ignored):
        project.write(".git/info/exclude", "".join(f"{line}\n" for line in ignored))
        project.local_config({"methodology": name})
        return "".join(line for line in project.ah("doctor").lines() if "methodology/local-writes-git" in line)
    return ask
