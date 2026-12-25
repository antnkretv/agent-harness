"""Config layers that a workflow run depends on and the config section of a workflow."""

import json

import pytest

from core.api import gates
from tests.engine.conftest import agent, echo

EXTRA = {"id": "extra", "uses": "shell", "with": {"run": "true"}}


def test_weaker_check_in_local_layer_is_doctor_finding_and_run_refusal(flow):
    flow.local_config({"checks": {"t-flow.make/done-file": "off"}})
    doctor = flow.ah("doctor")
    assert doctor.code == 1
    assert "core/layers" in doctor.findings()
    assert flow.ah("workflow", "run", "t-flow").refused(2)


@pytest.mark.parametrize("extra", [
    {"engine": {"limits": {"maxIterations": 0}}}, {"engine": {"unknown": 1}}, {"roles": {"developer": {"mode": "robot"}}},
])
def test_section_of_the_engine_outside_its_schema_is_refused(flow, extra):
    flow.config(extra)
    assert flow.ah("show", "config").refused(2)


def test_unquoted_off_is_a_string_in_yaml_1_2(flow, kit):
    flow.write(".ah/config.local.yaml", f"schema: {kit['schema']}\nchecks:\n  t-flow.make/done-file: off\n")
    assert "core/layers" in flow.ah("doctor").findings()


@pytest.mark.parametrize("section", [
    {"stages": {"may": {"enabled": False}}},
    {"stages": {"work": {"maxIterations": 99}}},
    {"stages": {"work": {"steps": {"write": {"enabled": False}}}}},
    {"stages": {"work": {"after": {"write": [EXTRA]}}}},
    {"after": {"work": [{"id": "again", "stage": "work"}]}},
    {"inputs": {"strict": "no"}},
])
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


@pytest.mark.parametrize("data", [
    {"stages": {"may": {"enabled": False}}},
    {"stages": {"must": {"with": {"word": "a"}, "maxIterations": 2, "steps": {"write": {"timeout": "5m"}}}}},
    {"stages": {"must": {"after": {"write": [EXTRA]}, "steps": {"extra": {"retry": 1}}}}},
    {"stages": {"must": {"with": {"word": None}}}},
    {"before": {"must": [{"id": "early", "stage": "spare"}]}, "stages": {"early": {"maxIterations": 2}}},
], ids=json.dumps)
def test_section_that_fits_the_workflow_has_no_findings(project, data):
    assert not section(project, data)


@pytest.mark.parametrize("data, named", [
    ({"stages": {"must": {"enabled": False}}}, "must"),
    ({"stages": {"no-such": {"enabled": False}}}, "no-such"),
    ({"before": {"no-such": [{"id": "spare"}]}}, "no-such"),
    ({"after": {"must": [{"id": "late", "stage": "no-such"}]}}, "no-such"),
    ({"after": {"must": [{"id": "may"}]}}, "may"),
    ({"stages": {"must": {"with": {"no-such": "a"}}}}, "no-such"),
    ({"stages": {"must": {"with": {"word": "b"}}}}, "word"),
    ({"stages": {"must": {"with": {"word": 1}}}}, "word"),
    ({"stages": {"must": {"with": {"word": "${{ .input.word }}"}}}}, ".input.word"),
    ({"stages": {"must": {"steps": {"no-such": {"retry": 1}}}}}, "no-such"),
    ({"stages": {"must": {"after": {"no-such": [EXTRA]}}}}, "no-such"),
    ({"stages": {"must": {"with": {"word": "${{ length(.run.deferred) }}"}}}}, "length"),
    ({"stages": {"may": {"after": {"write": [
        {"id": "hold", "uses": "wait", "with": {"event": "engine/human.reply"}, "retry": 1}]}}}}, "retry"),
    ({"stages": {"must": {"after": {"write": [{**EXTRA, "id": "write"}]}}}}, "write"),
], ids=json.dumps)
def test_section_outside_the_workflow_is_finding_and_run_refusal(project, data, named):
    found = section(project, data)
    assert found and all(named in line for line in found)
    assert project.ah("workflow", "run", "t-section").refused(2)


@pytest.mark.parametrize("stage, places, named", [
    ([{**EXTRA, "next": "no-such"}], None, "no-such"),
    ([{**EXTRA, "with": {"run": "echo ${{ .inputs.no-such }}"}}], None, ".inputs.no-such"),
    ([{**EXTRA, "with": {"run": "echo ${{ .stages.main.outcome }}"}}], None, ".stages.main"),
    ([agent("t-wrong.main/work", "t-wrong.main/no-such")], None, "t-wrong.main/no-such"),
    ([{**EXTRA, "uses": "git.no-such", "with": {}}], None, "git.no-such"),
    ([EXTRA], [{"id": "main", "onFailure": "no-such"}], "no-such"),
    ([EXTRA], [{"id": "main", "with": {"no-such": "a"}}], "no-such"),
    ([EXTRA], [{"id": "main", "if": "${{ .stages.no-such.outcome == null }}"}], ".stages.no-such"),
    ([EXTRA], [{"id": "main", "if": "${{ .stages.main.output.missing == null }}"}], ".stages.main.output.missing"),
    ([EXTRA], [{"id": "main"}, {"id": "again", "stage": "main"}], "main"),
    ([EXTRA], [{"id": "main", "if": "${{ .stage.main.outcome == null }}"}], ".stage.main"),
    ([{**EXTRA, "with": {"run": "echo ${{ .input.word }}"}}], None, ".input.word"),
    ([{"id": "hold", "uses": "wait", "with": {"event": "engine/human.replyy"}}], None, "engine/human.replyy"),
    ([{"id": "hold", "uses": "wait", "with": {"event": "core/no-such"}}], None, "core/no-such"),
    ([{**EXTRA, "if": '${{ .run.id != "none(1)" && length(.run.deferred) > 0 }}'}], None, "length"),
    ([EXTRA], [{"id": "main", "if": "${{ length(.run.deferred) == 0 }}"}], "length"),
    ([{"id": "hold", "uses": "wait", "with": {"event": "engine/human.reply"}, "retry": 1}], None, "retry"),
])
def test_workflow_file_that_refers_to_nothing_is_finding(project, stage, places, named):
    project.workflow("t-wrong", {"main": stage}, places)
    found = [line for line in project.ah("doctor").lines() if "engine/config" in line]
    assert found and named in found[0]
    assert project.ah("workflow", "run", "t-wrong").refused(2)


@pytest.mark.parametrize("given, named", [
    ({"accept": "As is"}, "revise"), ({"revise": "Fix"}, "accept"), ({"accept": "${{ null }}", "revise": "Fix"}, "accept"),
    ({"accept": "As is", "revise": "Fix", "event": "engine/run.finished"}, "engine/human.reply"),
], ids=json.dumps)
def test_human_is_given_two_choices_in_words_or_none(project, given, named):
    project.workflow("t-wrong", {"main": [{"id": "hold", "uses": "wait", "with": {"event": "engine/human.reply", **given}}]})
    result = project.ah("workflow", "run", "t-wrong")
    assert result.refused(2) and named in result.err


def test_checks_as_an_object_need_a_condition(project):
    project.workflow("t-wrong", {"main": [{**agent("t-wrong.main/work"), "acceptance": [{"gate": "checks"}]}]})
    [found] = [line for line in project.ah("doctor").lines() if "acceptance" in line]
    assert "t-wrong/stages/main/stage.yaml" in found
    assert project.ah("workflow", "run", "t-wrong").refused(2)


@pytest.mark.parametrize("uses", ["emit", "shell", "wait", "git.merge"])
def test_step_without_the_parameters_of_its_action_is_finding(project, uses):
    project.workflow("t-bare", {"main": [{"id": "a", "uses": uses}]})
    found = [line for line in project.ah("doctor").lines() if "t-bare" in line]
    assert found and "main/stage.yaml" in found[0] and "with" in found[0]
    assert project.ah("workflow", "run", "t-bare").refused(2)


def typed_flow(project, taken, given=None, **fields):
    """Doctor lines about t-typed, whose stage has these inputs and whose place gives them."""
    project.workflow("t-typed", {"main": {"inputs": taken, "steps": echo("a")}}, [{"id": "main", "with": given or {}}], **fields)
    return [line for line in project.ah("doctor").lines() if "t-typed" in line]


@pytest.mark.parametrize("spec, value", [
    ({"type": "integer"}, 7), ({"type": "integer", "default": 0}, None), ({"type": "boolean"}, False), ({"type": "list"}, ["a"]),
    ({"type": "map"}, {"a": 1}), ({"type": "integer"}, "${{ .run.id }}"), ({"type": "string", "default": "a", "enum": ["a"]}, None),
    ({"type": "string", "default": "a", "pattern": "^a$"}, None),
], ids=json.dumps)
def test_value_of_the_input_type_or_none_for_a_default_has_no_findings(project, spec, value):
    assert not typed_flow(project, {"word": spec}, {"word": value})


@pytest.mark.parametrize("spec, value", [
    ({"type": "integer"}, "7"), ({"type": "integer"}, True), ({"type": "boolean"}, "true"), ({"type": "string"}, 7),
    ({"type": "list"}, "a"), ({"type": "map"}, ["a"]), ({"type": "string"}, None),
], ids=json.dumps)
def test_value_outside_the_input_type_is_finding_and_run_refusal(project, spec, value):
    found = typed_flow(project, {"word": spec}, {"word": value})
    assert found and all("main.with.word" in line for line in found)
    assert project.ah("workflow", "run", "t-typed").refused(2)


@pytest.mark.parametrize("spec", [
    {"type": "integer", "default": "0"}, {"type": "string", "default": 5}, {"type": "boolean", "default": "no"},
    {"type": "string", "default": "c", "enum": ["a", "b"]},
], ids=json.dumps)
def test_default_outside_the_input_type_is_finding(project, spec):
    assert any("word.default" in line for line in typed_flow(project, {"word": spec}))
    project.workflow("t-typed", {"main": echo("a")}, inputs={"mode": spec})
    assert any("mode.default" in line for line in project.ah("doctor").lines())


@pytest.mark.parametrize("fields, named", [
    ({"outputs": {"text": "${{ .stages.main.output.text }}"}}, ".stages.main.output.text"),
    ({"outputs": {"text": "${{ .stages.no-such.outcome }}"}}, ".stages.no-such.outcome"),
    ({"outputs": {"text": "${{ .data.no-such }}"}}, ".data.no-such"),
    ({"inputs": {"kind": {"type": "string", "default": "a", "expects": {"b": {"no-such": ".+"}}}}}, "no-such"),
], ids=["output", "stage", "data", "expects"])
def test_outputs_and_expected_inputs_refer_to_what_exists(project, fields, named):
    found = typed_flow(project, {}, **fields)
    assert found and named in found[0]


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
    ({"writes": {"word": "${{ .data.count }}"}, "steps": [EXTRA]}, ".data.count"),
    ({"reads": {"word": "optional"}, "steps": echo("${{ .data.word.length }}")}, ".data.word.length"),
    ({"reads": {"word": "optional"}, "inputs": {"word": {"type": "string", "default": ""}}, "steps": [EXTRA]}, "inputs.word"),
    ({"reads": {"word": "always"}, "steps": [EXTRA]}, "reads.word"),
    ({"writes": {"word": "text"}, "steps": [EXTRA]}, "writes.word"),
], ids=["read", "write", "undeclared", "undeclared-write", "field", "input", "need", "value"])
def test_stage_uses_only_the_data_it_declares_and_the_workflow_has(project, stage, named):
    found = data_flow(project, {"main": stage})
    assert found and named in found[0]
    assert project.ah("workflow", "run", "t-data").refused(2)


@pytest.mark.parametrize("data, named", [
    ({"word": {"type": "Text"}}, "Text"),
    ({"word": {"type": "string", "input": "no-such"}}, "no-such"),
    ({"word": {"type": "string", "input": "count"}}, "int"),
    ({"word": {"type": "int", "kind": "task"}}, "string"),
    ({"word": {"type": "int", "kind": "branch"}}, "string"),
    ({"word": {"type": "int", "kind": "base"}}, "string"),
    ({"word": {"type": "string", "kind": "failure"}}, "StageFailure"),
    ({"word": {"type": "map", "file": True}}, "string"),
    ({"word": {"type": "string", "kind": "task"}, "text": {"type": "string", "kind": "task"}}, "task"),
    ({"word": {}}, "type"),
    ({"skip": {"type": "string"}}, "skip"),
], ids=json.dumps)
def test_data_with_a_wrong_declaration_are_finding(project, data, named):
    found = data_flow(project, {"main": echo("a")}, data=data, inputs={"count": {"type": "integer", "default": 0}})
    assert found and "data" in found[0] and named in found[0]


def test_type_of_the_data_comes_from_the_code_of_the_workflow(project):
    project.write(".ah/workflows/t-data/types.py", "from typing import TypedDict\n\n\nclass Text(TypedDict):\n    title: str\n")
    stage = {"reads": {"text": "optional"}, "steps": echo("${{ .data.text.title }}")}
    data = {"text": {"type": "Text"}, "failure": {"type": "StageFailure"}, "all": {"type": "list[Text]"}}
    assert not data_flow(project, {"main": stage}, data=data)
    stage["steps"] = echo("${{ .data.text.titel }}")
    assert ".data.text.titel" in data_flow(project, {"main": stage}, data=data)[0]
    project.write(".ah/workflows/t-data/types.py", "import no_such_module\n")
    assert "no_such_module" in data_flow(project, {"main": stage}, data=data)[0]


def test_project_adds_data_for_its_own_stages(project):
    stages = {"work": gives("word"), "own": gives("link"), "show": takes("required", "link", "word")}
    config = {"after": {"work": [{"id": "own"}, {"id": "show"}]}, "data": {"link": {"type": "string"}}}
    assert not data_flow(project, stages, [{"id": "work"}], config=config)
    config["data"]["word"] = {"type": "string"}
    assert "workflows.t-data.data.word" in data_flow(project, stages, [{"id": "work"}], config=config)[0]


NEVER = "${{ .run.id == \"\" }}"
ALSO = "${{ .run.attended && .run.id == \"\" }}"


# Источник обязательных данных: место, которое пишет их на каждом пути к читателю.
@pytest.mark.parametrize("places, config, sound", [
    ([{"id": "gives"}, {"id": "takes"}], {}, True),
    ([{"id": "takes"}, {"id": "gives"}], {}, False),
    ([{"id": "other"}, {"id": "takes"}], {}, False),
    ([{"id": "gives", "if": NEVER}, {"id": "takes"}], {}, False),
    ([{"id": "gives", "if": NEVER}, {"id": "takes", "if": NEVER}], {}, True),
    ([{"id": "gives", "if": NEVER}, {"id": "takes", "if": ALSO}], {}, True),
    ([{"id": "gives", "if": ALSO}, {"id": "takes", "if": NEVER}], {}, False),
    ([{"id": "gives", "if": NEVER}, {"id": "takes", "if": "${{ .stages.gives.outcome == \"success\" }}"}], {}, True),
    ([{"id": "gives", "if": NEVER}, {"id": "takes", "if": "${{ .data.word != null }}"}], {}, True),
    ([{"id": "gives", "if": NEVER}, {"id": "takes", "if": "${{ .data.count != null }}"}], {}, True),
    ([{"id": "gives", "if": NEVER}, {"id": "takes", "if": "${{ .data.word != null || .run.attended }}"}], {}, False),
    ([{"id": "gives", "optional": True}, {"id": "takes"}], {}, True),
    ([{"id": "gives", "optional": True}, {"id": "takes"}], {"stages": {"gives": {"enabled": False}}}, False),
    ([{"id": "gives", "optional": True}, {"id": "takes"}],
     {"stages": {"gives": {"enabled": False}}, "before": {"takes": [{"id": "own", "stage": "gives-too"}]}}, True),
    ([{"id": "other", "next": "takes"}, {"id": "gives"}, {"id": "takes"}], {}, False),
    ([{"id": "other", "onFailure": "takes"}, {"id": "gives"}, {"id": "takes"}], {}, False),
    ([{"id": "other", "onFailure": [{"if": NEVER, "next": "takes"}]}, {"id": "gives"}, {"id": "takes"}], {}, False),
    ([{"id": "gives"}, {"id": "takes"}, {"id": "other", "onFailure": "takes", "next": "end"}], {}, True),
    ([{"id": "other", "onFailure": "takes"}, {"id": "takes"}], {"after": {"other": [{"id": "own", "stage": "gives"}]}}, False),
    ([{"id": "other", "if": NEVER}, {"id": "takes"}], {"after": {"other": [{"id": "own", "stage": "gives"}]}}, False),
    ([{"id": "other"}, {"id": "takes"}], {"after": {"other": [{"id": "own", "stage": "gives"}]}}, True),
    ([{"id": "gives"}, {"id": "clears"}, {"id": "takes"}], {}, False),
    ([{"id": "gives"}, {"id": "clears", "if": NEVER}, {"id": "takes"}], {}, False),
    ([{"id": "gives"}, {"id": "clears", "optional": True}, {"id": "takes"}], {"stages": {"clears": {"enabled": False}}}, True),
    ([{"id": "other", "next": "end"}, {"id": "takes"}], {}, True),
], ids=str)
def test_required_data_have_a_source_on_every_way_to_the_place(project, places, config, sound):
    stages = {"gives": gives("word", "count"), "gives-too": gives("word"), "takes": takes(), "other": echo("other"),
              "clears": {"writes": {"word": None}, "steps": echo("clears")}}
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


@pytest.mark.parametrize("spec, sound", [
    ({"type": "string"}, True), ("string", True), ({"type": "string", "default": "a"}, True), ({"type": "string", "default": ""}, False)],
    ids=json.dumps)
def test_input_is_the_source_of_data_unless_it_may_be_empty(project, spec, sound):
    found = data_flow(project, {"main": takes()}, data={"word": {"type": "string", "input": "word"}}, inputs={"word": spec})
    assert bool(found) != sound


def test_failure_is_written_for_the_place_that_handles_it(project):
    data = {"cause": {"type": "StageFailure", "kind": "failure"}}
    stages = {"work": echo("work"), "tells": {"reads": {"cause": "required"}, "steps": echo("${{ .data.cause.step }}")}}
    assert not data_flow(project, stages, [{"id": "work", "onFailure": "tells", "next": "end"}, {"id": "tells"}], data=data)
    assert data_flow(project, stages, [{"id": "work", "onFailure": "tells"}, {"id": "tells"}], data=data)


def test_workflow_named_like_a_module_does_not_hide_its_gates(project):
    project.workflow("git", {"main": [agent("git.main/work", "git/evidence-diff")]})
    assert not [line for line in project.ah("doctor").lines() if "evidence-diff" in line]


@pytest.mark.parametrize("label, known", [("first", True), ("again", True), ("again.write", True), ("first.extra", True),
                                          ("work", False), ("again.extra", False), ("write", False)])
def test_label_of_a_check_is_a_place_or_its_step(project, label, known):
    project.workflow("t-label", {"work": echo("work")}, [{"id": "first", "stage": "work"}, {"id": "again", "stage": "work"}])
    project.config({"checks": {"project/ok": {"run": "true", "format": "exit-code", "on": label}},
                    "workflows": {"t-label": {"stages": {"first": {"after": {"write": [EXTRA]}}}}}})
    assert any("core/config" in line and label in line for line in project.ah("doctor").lines()) != known


def test_acceptance_of_an_inserted_step_turns_its_gate_on(in_project):
    in_project.workflow("t-own", {"work": {"gates": {"extra": {"run": "true", "format": "exit-code"}}, "steps": echo("work")}})
    assert "t-own.work/extra" not in gates.declared()
    in_project.config({"workflows": {"t-own": {"stages": {"work": {"after": {"write": [
        {**EXTRA, "acceptance": ["t-own.work/extra"]}]}}}}}})
    assert "t-own.work/extra" in gates.declared()
