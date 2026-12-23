"""Step context, registry.schema.json, workflow show, rules and eject."""

import hashlib
import json
import shutil
import textwrap

import pytest

from core.lib import yaml
from engine.api import context
from engine.api.types import NoRun
from tests.engine.conftest import echo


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
    result = flow.ah("show", "prompt", "t-flow.make/work")
    assert result.code == 0
    assert "Do the work." in result.out and ".ah/workflows/t-flow/stages/make/contracts/work.md" in result.out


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


def test_show_workflow_lists_places_and_the_source_of_every_file(flow):
    flow.workflow("t-order", {"work": echo("a"), "ask": echo("b")}, [
        {"id": "work"}, {"id": "work-ask", "stage": "ask", "optional": True}])
    flow.config({"workflows": {"t-order": {"stages": {"work-ask": {"enabled": False}}}}})
    lines = flow.ah("workflow", "show", "t-order").lines()
    assert lines[:2] == ["- work", "- work-ask (ask) [optional, off in the config]"]
    for file in ("workflow.yaml", "stages/work/stage.yaml", "stages/ask/stage.yaml"):
        assert f"# .ah/workflows/t-order/{file}" in lines


def built_in(project):
    """Name and directory of a workflow of the release and the name of its stage with a contract."""
    contract = min((project.machine.cache / "kit").glob("*/workflows/*/stages/*/contracts/*.md"))
    stage = contract.parents[1]
    return stage.parents[1], stage.name


def own_stage(project, name, stage):
    """Writes a stage of the project next to the stages of a workflow."""
    project.write(f".ah/workflows/{name}/stages/{stage}/stage.yaml",
                  json.dumps({"description": "Own stage", "steps": echo("own")}))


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
    first = yaml.load((source / "workflow.yaml").read_text(encoding="utf-8"))["stages"][0]["id"]
    project.config({"workflows": {source.name: {"after": {first: [{"id": "own-stage"}]}}}})
    assert not project.ah("doctor").findings() & {"core/config", "engine/config", "core/ejected"}
    shown = project.ah("workflow", "show", source.name)
    assert shown.lines()[1] == "- own-stage"
    assert f"# .ah/workflows/{source.name}/stages/own-stage/stage.yaml" in shown.lines()
    assert project.ah("workflow", "eject", source.name).code == 0
    assert (project.root / ".ah" / "workflows" / source.name / "stages" / "own-stage" / "stage.yaml").is_file()
    assert "core/ejected" not in project.ah("doctor").findings()


def test_own_stage_with_the_name_of_a_built_in_one_is_refused(project):
    source, stage = built_in(project)
    own_stage(project, source.name, stage)
    [line] = [line for line in project.ah("doctor").lines() if "core/config" in line]
    assert stage in line and "eject" in line
    assert project.ah("workflow", "run", source.name).refused(2)


FOUND = """\
from {root}words import WORD


def check():
    yield {{"ruleId": "t/found", "message": {{"text": f"{where} {{WORD}}"}}}}
"""


def found(project):
    """Words the doctor checks of FOUND say: their owner and the text of the code they import."""
    return {line.partition("t/found: ")[2] for line in project.ah("doctor").lines() if "t/found" in line}


@pytest.mark.parametrize("workflow, stage", [("t-own", "first-one"), ("t_own", "first_one")])
def test_directory_with_underscores_stands_for_a_name_with_hyphens(project, workflow, stage):
    base = f".ah/workflows/{workflow}"
    project.write(f"{base}/workflow.yaml", json.dumps({"name": "t-own", "version": 1, "stages": [{"id": "first-one"}]}))
    project.write(f"{base}/words.py", "WORD = 'shared'\n")
    project.write(f"{base}/doctor/own.py", FOUND.format(root="..", where="workflow"))
    project.write(f"{base}/stages/{stage}/stage.yaml", json.dumps({"description": "First", "steps": echo("a")}))
    project.write(f"{base}/stages/{stage}/doctor/own.py", FOUND.format(root="....", where="stage"))
    assert project.ah("workflow", "show", "t-own").lines()[0] == "- first-one"
    assert not project.ah("doctor").findings() & {"core/config", "engine/config"}
    assert found(project) == {"workflow shared", "stage shared"}


def test_own_stage_next_to_the_built_in_ones_uses_the_code_of_the_workflow(project):
    source, _ = built_in(project)
    (source / "words.py").write_text("WORD = 'built-in'\n", encoding="utf-8")
    own_stage(project, source.name, "own-stage")
    project.write(f".ah/workflows/{source.name}/stages/own-stage/doctor/own.py", FOUND.format(root="....", where="stage"))
    assert found(project) == {"stage built-in"}


@pytest.mark.parametrize("directory", ["", "stages/first-one"])
def test_two_directories_of_one_name_are_finding(project, directory):
    project.workflow("t-own", {"first-one": echo("a")})
    files = project.root / ".ah" / "workflows" / "t-own" / directory
    shutil.copytree(files, files.with_name(files.name.replace("-", "_")))
    [line] = [line for line in project.ah("doctor").lines() if "core/config" in line]
    assert str(files) in line and files.name.replace("-", "_") in line
    assert project.ah("workflow", "run", "t-own").refused(2)


def test_stage_of_no_workflow_is_finding(project):
    own_stage(project, "t-nowhere", "lost")
    [line] = [line for line in project.ah("doctor").lines() if "engine/config" in line]
    assert "t-nowhere" in line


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
