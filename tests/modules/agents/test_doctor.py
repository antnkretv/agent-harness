"""Doctor checks of the agents module."""

import json
import shutil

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


def test_agent_that_does_not_tell_subagents_apart_is_capabilities_finding(project):
    before = findings(project, "capabilities")
    project.manifest("agents.fake", capabilities={"parallel": False})
    [line] = set(findings(project, "capabilities")) - set(before)
    assert "agents/parallel" in line


def test_file_only_other_agents_read_is_unreachable(project):
    project.write(".cursor/rules/style.mdc", "rule\n")
    project.write(".cursor/skills/lint/SKILL.md", "skill\n")
    project.write(".cursor/skills/ah-dev/SKILL.md", "file of the kit\n")
    project.write(".fake-agent/rules/own.md", "rule\n")
    found = "\n".join(findings(project, "rules-unreachable"))
    assert ".cursor/rules/style.mdc" in found and ".cursor/skills/lint/SKILL.md" in found
    assert len(found.splitlines()) == 2
    project.write(".fake-agent/rules/style.md", "rule\n")
    project.write(".fake-agent/skills/lint/SKILL.md", "skill\n")
    assert not findings(project, "rules-unreachable")
    project.write(".agents/skills/test/SKILL.md", "skill\n")
    assert len(findings(project, "rules-unreachable")) == 1
    shutil.move(project.root / ".fake-agent/skills/lint", project.root / ".agents/skills/lint")
    (project.root / ".fake-agent/skills").rmdir()
    (project.root / ".fake-agent/skills").symlink_to("../.agents/skills")
    assert not findings(project, "rules-unreachable")


def test_files_and_hook_entries_are_as_sync_puts_them(agents):
    assert findings(agents, "machine")
    assert agents.ah("sync").code == 0
    assert not findings(agents, "machine")
    agents.write(".fake-agent/agents/ah-tester.md", "changed\n")
    [line] = findings(agents, "machine")
    assert ".fake-agent/agents/ah-tester.md" in line and "ah sync" in line
    agents.ah("sync")
    agents.user_file.write_text("{}", encoding="utf-8")
    [line] = findings(agents, "machine")
    assert "~/.fake/hooks.json" in line
