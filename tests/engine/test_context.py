"""Step context, registry.schema.json, workflow show, rules and eject."""

import hashlib
import textwrap

import pytest

from engine.api import context
from engine.api.types import NoRun


def sha(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


RULE = "# Python\n\nUse type hints.\n"


DOC = "# Architecture\n"


def registry(project, rule_hash=None, extra=""):
    """Writes .ah/registry.yaml with two rules on one file, a knowledge doc and an accepted override."""
    project.write("rules/python.md", RULE)
    project.write("docs/arch.md", DOC)
    project.write(".ah/registry.yaml", textwrap.dedent(f"""\
        schema: 2
        accepted: null
        rules:
          - id: python
            path: rules/python.md
            paths: ["**/*.py"]
            hash: "{rule_hash or sha(RULE)}"
          - id: everything
            path: rules/python.md
            paths: ["**"]
            roles: [reviewer]
            hash: "{sha(RULE)}"
        knowledge:
          - id: arch
            path: docs/arch.md
        overrides:
          - id: shorter
            text: Keep it short.
            status: accepted
        """) + extra)
    project.commit("registry")


def test_current_gives_agent_step_context(flow, in_project):
    attempt = flow.start("t-flow", "--note", "hi")
    current = context.current()
    assert current["workflow"] == "t-flow"
    assert current["step"] == "work"
    assert current["attempt"] == attempt
    assert current["role"] == "developer"
    assert current["mode"] == "session"
    assert current["inputs"]["note"] == "hi"
    assert current["base"] == "main"
    assert current["prompts"]


def test_current_selects_rules_by_paths_and_role(flow, in_project):
    registry(flow)
    flow.git("checkout", "-q", "-b", "task")
    flow.write("app.py", "x = 1\n")
    flow.commit("app")
    flow.start()
    rules = {r["id"]: r for r in context.current()["rules"]}
    assert set(rules) == {"python"}
    assert rules["python"]["path"] == "rules/python.md"
    assert rules["python"]["why"] == "paths"
    assert [d["id"] for d in context.current()["knowledge"]] == ["arch"]


def test_language_setting_reaches_context(flow, in_project):
    flow.config({"language": "ru"})
    flow.commit("lang")
    flow.start()
    assert context.current()["language"] == "ru"


def test_current_outside_run_raises_no_run(flow, in_project):
    with pytest.raises(NoRun):
        context.current()


def test_show_rules_lists_registry_entries(project):
    registry(project)
    result = project.ah("workflow", "rules")
    assert result.code == 0
    assert "python" in result.out and "rules/python.md" in result.out


def test_show_workflow_prints_effective_text_with_source(flow):
    result = flow.ah("workflow", "show", "t-flow")
    assert result.code == 0
    assert "t-flow" in result.out and ".ah/workflows/t-flow" in result.out


def test_show_prompt_prints_contract_with_source(flow):
    result = flow.ah("show", "prompt", "t-flow/work")
    assert result.code == 0
    assert "Do the work." in result.out and ".ah/workflows/t-flow/contracts/work.md" in result.out


def test_eject_copies_kit_workflow_and_doctor_reports_difference(project):
    result = project.ah("workflow", "eject", "review")
    assert result.code == 0
    copy = project.root / ".ah" / "workflows" / "review" / "workflow.yaml"
    assert copy.exists()
    copy.write_text(copy.read_text(encoding="utf-8") + "\n# changed\n", encoding="utf-8")
    assert "core/ejected" in project.ah("doctor").findings()


def test_eject_unknown_id_is_invalid(project):
    assert project.ah("workflow", "eject", "no-such-workflow").refused(2)


def test_registry_hash_mismatch_is_doctor_finding(project):
    registry(project, rule_hash="0" * 64)
    doctor = project.ah("doctor")
    assert doctor.code == 1
    assert "engine/registry" in doctor.findings()


@pytest.mark.parametrize("extra", ["unknown: 1\n", "skills:\n  - id: s\n    path: skills/s/SKILL.md\n"])
def test_registry_outside_schema_is_doctor_finding(project, extra):
    registry(project, extra=extra)
    doctor = project.ah("doctor")
    assert doctor.code == 1
    assert "engine/registry" in doctor.findings()
