"""Doctor checks of the agents module."""

import json

import pytest


def findings(project, check):
    return [line for line in project.ah("doctor").lines() if f"agents/{check}" in line]


@pytest.mark.parametrize("gate, found", [
    ({"requires": ["file.read"]}, 1),
    ({"requires": ["file.read"], "fallback": ["transcript"]}, 0),
    ({"requires": ["stop"]}, 0),
])
def test_gate_requiring_hook_events_the_agent_lacks_is_capabilities_finding(project, gate, found):
    project.write(".ah/workflows/t-reads/workflow.yaml", json.dumps(
        {"name": "t-reads", "version": 1, "stages": [{"id": "main"}]}))
    project.write(".ah/workflows/t-reads/stages/main/stage.yaml", json.dumps({
        "description": "Agent step with a gate",
        "gates": {"reads": {"run": "true", "format": "exit-code", **gate}},
        "steps": [{"id": "work", "uses": "agent", "report": "t-reads.main/work", "acceptance": ["t-reads.main/reads"],
                   "with": {"role": "developer", "prompt": "t-reads.main/work"}}],
    }))
    assert len(findings(project, "capabilities")) == found


def test_rule_file_outside_the_registry_is_finding(project):
    project.write(".fake-agent/rules/listed.md", "rule\n")
    project.commit("rule")
    project.write(".fake-agent/rules/unlisted.md", "rule\n")
    project.write(".fake-agent/skills/ah-issue-dev/SKILL.md", "file of the kit\n")
    assert not findings(project, "rules-unregistered")
    rule = {"id": "listed", "path": ".fake-agent/rules/listed.md", "paths": ["**"], "hash": "0" * 64}
    project.write(".ah/registry.yaml", json.dumps({"schema": 2, "accepted": None, "rules": [rule]}))
    [line] = findings(project, "rules-unregistered")
    assert ".fake-agent/rules/unlisted.md" in line
