"""Config layers that a workflow run depends on and the config section of a workflow."""

import json

import pytest

from tests.engine.conftest import echo

EXTRA = {"id": "extra", "uses": "shell", "with": {"run": "true"}}


def test_weaker_check_in_local_layer_is_doctor_finding_and_run_refusal(flow):
    flow.local_config({"checks": {"t-flow.make/done-file": "off"}})
    doctor = flow.ah("doctor")
    assert doctor.code == 1
    assert "core/layers" in doctor.findings()
    assert flow.ah("workflow", "run", "t-flow").refused(2)


def test_unquoted_off_is_a_string_in_yaml_1_2(flow, kit):
    flow.write(".ah/config.local.yaml", f"schema: {kit['schema']}\nchecks:\n  t-flow.make/done-file: off\n")
    assert "core/layers" in flow.ah("doctor").findings()


@pytest.mark.parametrize("section", [{"stages": {"may": {"enabled": False}}}, {"inputs": {"strict": "no"}}])
def test_personal_layer_may_not_change_stages_and_project_inputs(project, section):
    project.workflow("t-strict", {"work": echo("work"), "may": echo("may")}, [{"id": "work"}, {"id": "may", "optional": True}],
                     inputs={"strict": {"type": "string", "default": "yes", "layer": "project"}, "note": {"type": "string"}})
    project.local_config({"workflows": {"t-strict": {"inputs": {"note": "personal"}}}})
    assert "core/layers" not in project.ah("doctor").findings()
    project.local_config({"workflows": {"t-strict": section}})
    assert "core/layers" in project.ah("doctor").findings()
    assert project.ah("workflow", "run", "t-strict").refused(2)


SECTION_FLOW = {
    "must": {"inputs": {"word": {"type": "string", "default": "", "enum": ["", "a"]}}, "steps": echo("must")},
    "may": echo("may"),
    "spare": echo("spare"),
}


def section(project, data):
    """Doctor lines about a config section of t-section with a required place and an optional one."""
    project.workflow("t-section", SECTION_FLOW, [{"id": "must"}, {"id": "may", "optional": True}], commit=False)
    project.config({"workflows": {"t-section": data}})
    project.commit("section")
    result = project.ah("doctor")
    assert "core/config" not in result.findings(), result.out
    return [line for line in result.lines() if "engine/config" in line]


@pytest.mark.parametrize("data, named", [
    ({"stages": {"must": {"enabled": False}}}, "must"),
    ({"after": {"must": [{"id": "late", "stage": "no-such"}]}}, "no-such"),
    ({"stages": {"must": {"with": {"no-such": "a"}}}}, "no-such"),
    ({"stages": {"must": {"with": {"word": "b"}}}}, "word"),
], ids=json.dumps)
def test_section_outside_the_workflow_is_finding_and_run_refusal(project, data, named):
    found = section(project, data)
    assert found and all(named in line for line in found)
    assert project.ah("workflow", "run", "t-section").refused(2)


@pytest.mark.parametrize("stage, places, named", [
    ([{**EXTRA, "next": "no-such"}], None, "no-such"),
    ([{**EXTRA, "with": {"run": "echo ${{ .inputs.no-such }}"}}], None, ".inputs.no-such"),
    ([{**EXTRA, "uses": "git.no-such", "with": {}}], None, "git.no-such"),
    ([EXTRA], [{"id": "main", "onFailure": "no-such"}], "no-such"),
])
def test_workflow_file_that_refers_to_nothing_is_finding(project, stage, places, named):
    project.workflow("t-wrong", {"main": stage}, places)
    found = [line for line in project.ah("doctor").lines() if "engine/config" in line]
    assert found and named in found[0]
    assert project.ah("workflow", "run", "t-wrong").refused(2)


@pytest.mark.parametrize("fields", [
    {"inputs": {name: {"type": "string", "default": "", "alias": "a"} for name in ("one", "two")}}, {"alias": "issue-dev"}])
def test_short_name_taken_twice_is_finding(project, fields):
    project.workflow("t-twice", {"main": [EXTRA]}, **fields)
    assert any("t-twice" in line for line in project.ah("doctor").lines() if "engine/config" in line)


def data_flow(project, stages, places=None, data=None, config=None, **fields):
    """Doctor lines about t-data, whose data are a word and a number unless the test names others."""
    project.workflow("t-data", stages, places, commit=False,
                     data={"word": {"type": "string"}, "count": {"type": "int"}} if data is None else data, **fields)
    project.config({"workflows": {"t-data": config or {}}})
    project.commit("data")
    return [line for line in project.ah("doctor").lines() if "t-data" in line]


def gives(*names, **fields):
    return {"writes": {name: "${{ .run.id }}" for name in names}, "steps": echo("gives"), **fields}


def takes(need="required", *names):
    names = names or ("word",)
    return {"reads": dict.fromkeys(names, need), "steps": echo(" ".join(f"${{{{ .data.{name} }}}}" for name in names))}


@pytest.mark.parametrize("stage, named", [
    ({"reads": {"no-such": "optional"}, "steps": [EXTRA]}, "reads.no-such"),
    ({"writes": {"no-such": None}, "steps": [EXTRA]}, "writes.no-such"),
    ({"steps": echo("${{ .data.word }}")}, ".data.word"),
], ids=["read", "write", "undeclared"])
def test_stage_uses_only_the_data_it_declares_and_the_workflow_has(project, stage, named):
    found = data_flow(project, {"main": stage})
    assert found and named in found[0]
    assert project.ah("workflow", "run", "t-data").refused(2)


def test_type_of_the_data_comes_from_the_code_of_the_workflow(project):
    project.write(".ah/workflows/t-data/types.py", "from typing import TypedDict\n\n\nclass Text(TypedDict):\n    title: str\n")
    stage = {"reads": {"text": "optional"}, "steps": echo("${{ .data.text.title }}")}
    data = {"text": {"type": "Text"}}
    assert not data_flow(project, {"main": stage}, data=data)
    stage["steps"] = echo("${{ .data.text.titel }}")
    assert ".data.text.titel" in data_flow(project, {"main": stage}, data=data)[0]


def test_project_adds_data_for_its_own_stages(project):
    stages = {"work": gives("word"), "own": gives("link"), "show": takes("required", "link", "word")}
    config = {"after": {"work": [{"id": "own"}, {"id": "show"}]}, "data": {"link": {"type": "string"}}}
    assert not data_flow(project, stages, [{"id": "work"}], config=config)


NEVER = "${{ .run.id == \"\" }}"


@pytest.mark.parametrize("places, config, sound", [
    ([{"id": "gives"}, {"id": "takes"}], {}, True),
    ([{"id": "takes"}, {"id": "gives"}], {}, False),
    ([{"id": "gives", "if": NEVER}, {"id": "takes"}], {}, False),
    ([{"id": "gives", "if": NEVER}, {"id": "takes", "if": "${{ .data.word != null }}"}], {}, True),
    ([{"id": "gives", "optional": True}, {"id": "takes"}], {"stages": {"gives": {"enabled": False}}}, False),
    ([{"id": "gives", "optional": True}, {"id": "takes"}],
     {"stages": {"gives": {"enabled": False}}, "before": {"takes": [{"id": "own", "stage": "gives-too"}]}}, True),
    ([{"id": "other", "onFailure": "takes"}, {"id": "gives"}, {"id": "takes"}], {}, False),
], ids=str)
def test_required_data_have_a_source_on_every_way_to_the_place(project, places, config, sound):
    stages = {"gives": gives("word"), "gives-too": gives("word"), "takes": takes(), "other": echo("other")}
    found = data_flow(project, stages, places, config=config)
    assert not found if sound else found and "takes" in found[0] and "word" in found[0]
    assert project.ah("workflow", "run", "t-data").refused(2) != sound
    stages["takes"] = takes("optional")
    assert not data_flow(project, stages, places, config=config)


def test_flag_that_skips_the_only_source_is_refused(project):
    places = [{"id": "gives", "optional": True}, {"id": "takes"}]
    assert not data_flow(project, {"gives": gives("word"), "takes": takes()}, places)
    result = project.ah("workflow", "run", "t-data", "--skip", "gives")
    assert result.refused(2)
    assert "takes" in result.err and "word" in result.err
