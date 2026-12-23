"""Declaration of the diagnose workflow: files, the limit of diagnoses and the request for a fix."""

import json

from tests.conftest import SRC


def test_files_refer_to_what_exists(workflow):
    assert not workflow.findings
    assert not workflow.unread()
    assert not workflow.unwritten()
    assert not workflow.carried()
    assert not workflow.last()


def test_inputs_that_name_the_task(workflow):
    assert workflow.names() == {"environment", "alert"}


def test_pause_is_a_duration_as_the_engine_takes_it(workflow):
    stage = json.loads((SRC / "engine/schemas/stage.schema.json").read_text(encoding="utf-8"))
    pauses = [owner["inputs"]["pause"]["pattern"] for owner in (workflow.data, workflow.stages["triage"])]
    assert pauses == [stage["$defs"]["duration"]["pattern"]] * 2


def test_alert_within_its_limit_or_pause_is_not_diagnosed(workflow):
    assert [workflow.places[name]["if"] for name in ("diagnose", "record")] == ["${{ .data.due }}"] * 2


def test_fix_is_an_event_and_not_a_call(workflow):
    [request] = [step for step in workflow.stages["record"]["steps"] if step["id"] == "request-fix"]
    assert request["if"] == "${{ .data.report.fix }}"
    assert request["with"]["data"]["link"] == "Refs"
    assert workflow.emitted() == {"diagnose.record/fix.requested", "diagnose.record/finished"}


def test_first_diagnosis_of_an_issue_without_counters_starts(workflow):
    writes = workflow.stages["triage"]["writes"]
    assert ".data.count == null || .steps.data.output.data.lastAt == null ||" in " ".join(writes["due"].split())
    assert writes["count"].endswith(": 0 }}")
