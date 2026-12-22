"""core.api.context, registry.schema.json, ah show and ah eject."""

import hashlib
import textwrap
from pathlib import Path

import pytest

from core.api import context
from core.api.types import NoRun, TemplateMissing


def sha(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


SRC = Path(__file__).resolve().parents[2] / "src"
RULE = "# Python\n\nUse type hints.\n"
COMMIT = {"Title": "T", "Body": "B", "Branch": "task", "IssueKey": "#1"}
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


def test_diff_includes_committed_uncommitted_and_untracked(in_project):
    in_project.git("checkout", "-q", "-b", "task")
    in_project.write("committed.txt", "1")
    in_project.commit("one")
    in_project.write("README.md", "changed\n")
    in_project.write("untracked.txt", "new")
    assert sorted(context.diff("main")) == ["README.md", "committed.txt", "untracked.txt"]


def test_diff_defaults_to_configured_base(in_project):
    in_project.git("checkout", "-q", "-b", "task")
    in_project.write("x.txt", "1")
    assert context.diff() == ["x.txt"]


def test_render_substitutes_values(in_project):
    in_project.write(".ah/templates/t-owner/hello.md", "Hello, ${Name}!\n")
    assert context.render("t-owner/hello", {"Name": "Ann"}).strip() == "Hello, Ann!"


def test_render_kit_template(in_project):
    assert context.render("git/commit-message", COMMIT).splitlines()[0] == "T"


def test_render_project_template_overrides_kit_template(in_project):
    in_project.write(".ah/templates/git/commit-message.md", "Project ${Body}\n")
    assert context.render("git/commit-message", {"Body": "text"}).strip() == "Project text"


def test_render_append_file_extends_kit_template(in_project):
    in_project.write(".ah/templates/git/commit-message.append.md", "Tail ${IssueKey}\n")
    kit = (SRC / "modules" / "git" / "templates" / "commit-message.md").read_text(encoding="utf-8")
    expected = kit
    for name, value in COMMIT.items():
        expected = expected.replace("${" + name + "}", value)
    rendered = context.render("git/commit-message", COMMIT)
    assert rendered.startswith(expected.rstrip())
    assert rendered.rstrip().endswith("Tail #1")


def test_render_unknown_template_raises(in_project):
    with pytest.raises(TemplateMissing):
        context.render("t-owner/none", {})


def test_current_outside_run_raises_no_run(flow, in_project):
    with pytest.raises(NoRun):
        context.current()


def test_show_rules_lists_registry_entries(project):
    registry(project)
    result = project.ah("show", "rules")
    assert result.code == 0
    assert "python" in result.out and "rules/python.md" in result.out


def test_show_workflow_prints_effective_text_with_source(flow):
    result = flow.ah("show", "workflow", "t-flow")
    assert result.code == 0
    assert "t-flow" in result.out and ".ah/workflows/t-flow" in result.out


def test_show_prompt_prints_contract_with_source(flow):
    result = flow.ah("show", "prompt", "t-flow/work")
    assert result.code == 0
    assert "Do the work." in result.out and ".ah/workflows/t-flow/contracts/work.md" in result.out


def test_show_prompt_and_template_of_core(project):
    assert project.ah("show", "prompt", "no-owner/no-prompt").refused(2)
    result = project.ah("show", "template", "git/commit-message")
    assert result.code == 0 and result.out.strip()


def test_show_unknown_kind_is_invalid(project):
    assert project.ah("show", "nothing").refused(2)


def test_eject_copies_kit_workflow_and_doctor_reports_difference(project):
    result = project.ah("eject", "workflow", "review")
    assert result.code == 0
    copy = project.root / ".ah" / "workflows" / "review" / "workflow.yaml"
    assert copy.exists()
    copy.write_text(copy.read_text(encoding="utf-8") + "\n# changed\n", encoding="utf-8")
    assert "core/ejected" in project.ah("doctor").findings()


def test_eject_unknown_id_is_invalid(project):
    assert project.ah("eject", "workflow", "no-such-workflow").refused(2)


def test_registry_hash_mismatch_is_doctor_finding(project):
    registry(project, rule_hash="0" * 64)
    doctor = project.ah("doctor")
    assert doctor.code == 1
    assert "core/registry" in doctor.findings()


@pytest.mark.parametrize("extra", ["unknown: 1\n", "skills:\n  - id: s\n    path: skills/s/SKILL.md\n"])
def test_registry_outside_schema_is_doctor_finding(project, extra):
    registry(project, extra=extra)
    doctor = project.ah("doctor")
    assert doctor.code == 1
    assert "core/registry" in doctor.findings()
