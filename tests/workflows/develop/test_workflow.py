"""Declaration of the develop workflow: what only the project sets and the round limit."""

import json

import pytest

from core.lib import yaml
from tests.conftest import SRC

LIMIT = "${{ .inputs.rounds }}"


def steps(workflow):
    text = (SRC / "workflows" / workflow / "workflow.yaml").read_text(encoding="utf-8")
    return {step["id"]: step for step in yaml.load(text)["steps"]}


@pytest.mark.parametrize("section", [
    {"steps": {"review": {"enabled": False}}},
    {"steps": {"fix": {"maxIterations": 99}}},
    {"inputs": {"rounds": "0"}},
    {"inputs": {"review": "ci"}},
    {"inputs": {"checks": "none"}},
    {"inputs": {"merge": "agent"}},
    {"settings": {"tests": {"e2e": {"run": "true", "format": "exit-code"}}}},
], ids=json.dumps)
def test_personal_layer_may_not_weaken_the_workflow(project, section):
    project.local_config({"workflows": {"develop": section}})
    assert "core/layers" in project.ah("doctor").findings()
    assert project.ah("gate").refused(2)


def test_personal_layer_may_choose_what_does_not_weaken_the_checks(project):
    project.local_config({"workflows": {"develop": {"inputs": {"worktree": True}}}})
    assert "core/layers" not in project.ah("doctor").findings()


def test_round_limit_covers_every_step_of_the_loop():
    develop, review = steps("develop"), steps("review")
    order = list(develop)
    loop = ["review", *order[order.index("fix"):order.index("fix-push") + 1]]
    assert develop["fix-push"]["next"] == "review" and develop["review"]["onFailure"] == "fix"
    assert {name for name in loop if develop[name].get("maxIterations") != LIMIT} == set()
    assert develop["review"]["with"]["inputs"]["rounds"] == LIMIT
    assert {name for name, step in review.items() if step.get("maxIterations") != LIMIT} == set()
