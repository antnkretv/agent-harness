"""Step context, registry.schema.json, workflow show, rules and eject."""

import hashlib
import json
import shutil
import textwrap

import pytest

from engine.api import context
from engine.api.types import NoRun
from tests.engine.conftest import agent, echo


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
    assert (current["stage"], current["step"]) == ("make", "work")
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


def test_form_of_a_report_names_the_types_of_the_commit_fields(flow):
    started = flow.ah("workflow", "run", "t-flow")
    assert '"summary": "str"' in started.out and '"breaking": "bool, optional"' in started.out


def test_form_of_a_report_names_the_fields_of_its_types(flow):
    flow.contract("t-flow.make/work", "  common: [requirements]\n  found: {type: \"list[Requirement]\", description: What to do}")
    flow.commit("form")
    form = flow.ah("workflow", "run", "t-flow").out.partition("## Как сдать отчет")[2]
    found = next(line for line in form.splitlines() if '"found"' in line)
    assert all(word in found for word in ("What to do", "text: str", "quote: str", "open | done | deferred | dropped"))
    assert "propose" in form and "defer | drop" in form


def test_current_outside_run_raises_no_run(flow, in_project):
    with pytest.raises(NoRun):
        context.current()


def test_show_rules_lists_registry_entries(project):
    registry(project)
    result = project.ah("workflow", "rules")
    assert result.code == 0
    assert "python" in result.out and "rules/python.md" in result.out


def test_text_missing_in_a_stage_comes_from_its_workflow(flow):
    flow.write(".ah/workflows/t-flow/prompts/code.md", "Text of the workflow.\n")
    flow.write(".ah/prompts/t-flow/code.append.md", "Added for every stage.\n")
    flow.write(".ah/prompts/t-flow.make/code.append.md", "Added for the stage.\n")
    shown = [flow.ah("show", "prompt", f"{owner}/code").out for owner in ("t-flow.make", "t-flow.tell")]
    assert [line for line in shown[0].splitlines() if line.startswith(("Text", "Added"))] == [
        "Text of the workflow.", "Added for every stage.", "Added for the stage."]
    assert "Added for the stage." not in shown[1]
    flow.write(".ah/workflows/t-flow/stages/make/prompts/code.md", "Text of the stage.\n")
    assert "Text of the workflow." not in flow.ah("show", "prompt", "t-flow.make/code").out


def built_in(project):
    """Name and directory of a workflow of the release and the name of its stage with a contract."""
    contract = min((project.machine.cache / "kit").glob("*/workflows/*/stages/*/contracts/*.md"))
    stage = contract.parents[1]
    return stage.parents[1], stage.name


def own_stage(project, name, stage):
    """Writes a stage of the project next to the stages of a workflow."""
    project.write(f".ah/workflows/{name}/stages/{stage}/stage.yaml",
                  json.dumps({"steps": echo("own")}))


def test_eject_copies_kit_workflow_and_doctor_reports_difference(project):
    source, stage = built_in(project)
    result = project.ah("workflow", "eject", source.name)
    assert result.code == 0
    copy = project.root / ".ah" / "workflows" / source.name
    assert {path.relative_to(copy) for path in copy.rglob("*") if path.is_file()} == {
        path.relative_to(source) for path in source.rglob("*") if path.is_file() and "__pycache__" not in path.parts}
    assert not project.ah("doctor").findings() & {"core/ejected", "core/config", "engine/config"}
    file = copy / "stages" / stage / "stage.yaml"
    file.write_text(file.read_text(encoding="utf-8") + "\n# changed\n", encoding="utf-8")
    assert "core/ejected" in project.ah("doctor").findings()


def test_version_of_a_copy_other_than_the_kit_one_is_finding(project):
    source, _ = built_in(project)
    project.ah("workflow", "eject", source.name)
    assert "engine/workflow-version" not in project.ah("doctor").findings()
    file = project.root / ".ah" / "workflows" / source.name / "workflow.yaml"
    file.write_text(file.read_text(encoding="utf-8").replace("\nversion: 1\n", "\nversion: 7\n"), encoding="utf-8")
    [line] = [line for line in project.ah("doctor").lines() if "engine/workflow-version" in line]
    assert "7" in line and "1" in line


def test_project_adds_a_stage_without_a_copy_of_the_workflow(project):
    source, _ = built_in(project)
    own_stage(project, source.name, "own-stage")
    first = project.ah("workflow", "show", source.name).lines()[0].removeprefix("- ")
    project.config({"workflows": {source.name: {"after": {first: [{"id": "own-stage"}]}}}})
    assert not project.ah("doctor").findings() & {"core/config", "engine/config", "core/ejected"}
    shown = project.ah("workflow", "show", source.name)
    assert shown.lines()[1] == "- own-stage"
    assert f"# .ah/workflows/{source.name}/stages/own-stage/stage.yaml" in shown.lines()


def test_own_stage_with_the_name_of_a_built_in_one_is_refused(project):
    source, stage = built_in(project)
    own_stage(project, source.name, stage)
    [line] = [line for line in project.ah("doctor").lines() if "core/config" in line]
    assert stage in line and "eject" in line
    assert project.ah("workflow", "run", source.name).refused(2)


def test_two_directories_of_one_name_are_finding(project):
    project.workflow("t-own", {"first-one": echo("a")})
    files = project.root / ".ah" / "workflows" / "t-own" / "stages" / "first-one"
    shutil.copytree(files, files.with_name(files.name.replace("-", "_")))
    [line] = [line for line in project.ah("doctor").lines() if "core/config" in line]
    assert str(files) in line and files.name.replace("-", "_") in line
    assert project.ah("workflow", "run", "t-own").refused(2)


def test_eject_unknown_id_is_invalid(project):
    assert project.ah("workflow", "eject", "no-such-workflow").refused(2)


def test_registry_hash_mismatch_is_doctor_finding(project):
    registry(project, rule_hash="0" * 64)
    doctor = project.ah("doctor")
    assert doctor.code == 1
    assert "engine/registry" in doctor.findings()


def test_registry_outside_schema_is_doctor_finding(project):
    registry(project, extra="unknown: 1\n")
    doctor = project.ah("doctor")
    assert doctor.code == 1
    assert "engine/registry" in doctor.findings()


def inserted(project):
    """Workflow whose place work goes to last and whose step a goes to c, both with inserts of the project."""
    def shell(name, **fields):
        return {**echo(name)[0], "id": name, **fields}

    project.workflow("t-ways", {"work": [shell("a", next="c"), shell("b"), shell("c", onFailure="a")], "last": echo("last"), "spare": echo("spare")},
                     [{"id": "work", "next": "last", "onFailure": "last"}, {"id": "middle", "stage": "spare"}, {"id": "last"}])
    project.config({"workflows": {"t-ways": {
        "before": {"last": [{"id": "early", "stage": "spare"}]},
        "after": {"work": [{"id": "late", "stage": "spare"}]},
        "stages": {"work": {"before": {"c": [shell("before-c")]}, "after": {"a": [shell("after-a")]}}}}}})


def test_show_workflow_prints_the_way_through_the_inserts_of_the_project(project):
    inserted(project)
    result = project.ah("workflow", "show", "t-ways")
    assert result.out.splitlines()[:10] == [
        "- work [on failure early]",
        "  - a",
        "  - after-a [then before-c]",
        "  - b",
        "  - before-c",
        "  - c [on failure a]",
        "- late (spare) [then early]",
        "- middle (spare)",
        "- early (spare)",
        "- last",
    ]


def test_empty_parameter_of_a_step_hides_the_data_of_the_same_name(flow):
    flow.workflow("t-notes", {"main": {"reads": {"note": "optional", "other": "optional"}, "steps": [
        agent("t-notes.main/work", note="${{ .data.other }}", advice="${{ .data.note }}")]}},
        inputs={"note": {"type": "string"}}, data={"note": {"type": "string", "input": "note"}, "other": {"type": "string"}})
    result = flow.ah("workflow", "run", "t-notes", "--note", "shorter")
    assert result.code == 0, result.err
    assert '"advice": "shorter"' in result.out and '"note"' not in result.out
