"""engine.api.journal, ah workflow log, event envelope schema and data of engine event types."""

import hashlib
import json
import re
import sys
import types
import typing
from pathlib import Path
from typing import Any, Literal, Union, get_args, get_origin

import pytest

from core.api import process
from engine.api import journal
from engine.api import types as api_types

EVENTS = json.loads((Path(__file__).resolve().parents[2] / "src" / "engine" / "events.json").read_text(encoding="utf-8"))
ENVELOPE = {"time", "run", "type", "version", "source", "data"}
OPTIONAL = {"workflow", "stage", "step", "agent", "model"}


def matches(value: Any, hint: Any) -> bool:
    """Light check of a JSON value against a type hint from engine/api/types.py."""
    origin = get_origin(hint)
    if hint is Any:
        return True
    if origin in (Union, types.UnionType):
        return any(matches(value, h) for h in get_args(hint))
    if origin is Literal:
        return value in get_args(hint)
    if typing.is_typeddict(hint):
        if not isinstance(value, dict):
            return False
        hints = typing.get_type_hints(hint)
        if set(value) - set(hints) or hint.__required_keys__ - set(value):
            return False
        return all(matches(value[k], hints[k]) for k in value)
    if origin is list:
        return isinstance(value, list) and all(matches(v, get_args(hint)[0]) for v in value)
    if origin is dict:
        return isinstance(value, dict)
    if hint is int:
        return isinstance(value, int) and not isinstance(value, bool)
    return isinstance(value, hint)


def check_envelope(event):
    assert ENVELOPE <= set(event) <= ENVELOPE | OPTIONAL
    assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{3}Z", event["time"])
    assert re.fullmatch(r"[a-z0-9.-]+/[a-z0-9.-]+", event["type"])
    assert re.fullmatch(r"local|ci:.+", event["source"])
    assert isinstance(event["version"], int) and event["version"] >= 1


def finished_run(flow):
    flow.report(flow.start())
    flow.done()
    assert flow.report(flow.attempt()).code == 0


def test_log_jsonl_lines_follow_event_schema(flow):
    finished_run(flow)
    events = flow.events()
    assert events
    for event in events:
        check_envelope(event)
        assert event["source"] == "local"


def test_core_event_data_follows_declared_types(flow):
    finished_run(flow)
    for event in flow.events():
        if event["type"].startswith("engine/"):
            declared = EVENTS[event["type"].removeprefix("engine/")]
            assert event["version"] == declared["version"]
            assert matches(event["data"], getattr(api_types, declared["data"])), event


def test_log_json_is_for_agent(flow):
    finished_run(flow)
    result = flow.ah("workflow", "log", "--json")
    assert result.code == 0
    json.loads(result.out)


def test_log_and_summary_print_for_human(flow):
    finished_run(flow)
    assert flow.ah("workflow", "log").code == 0
    summary = flow.ah("workflow", "log", "--summary")
    assert summary.code == 0
    assert summary.out.strip()


def test_emit_and_read_in_current_run(flow, in_project):
    flow.start()
    event = journal.emit("t-flow/noted", {"text": "from module"}, step="work")
    check_envelope(event)
    assert event["step"] == "work"
    read = list(journal.read(types=["t-flow/noted"]))
    assert read[-1]["data"] == {"text": "from module"}
    assert read[-1]["run"] == event["run"]


def test_read_filters_by_step_and_keeps_order(flow, in_project):
    flow.start()
    events = list(journal.read())
    assert [e["time"] for e in events] == sorted(e["time"] for e in events)
    prepare = list(journal.read(step="prepare"))
    assert prepare
    assert all(e.get("step") == "prepare" for e in prepare)


def test_read_other_run_by_id(flow, in_project):
    flow.start()
    run = list(journal.read())[0]["run"]
    assert flow.ah("workflow", "cancel", "--reason", "next").code == 0
    flow.start()
    assert list(journal.read())[0]["run"] != run
    assert list(journal.read(run=run))[0]["run"] == run


@pytest.mark.parametrize("type_, data", [
    ("t-flow/noted", {"text": 1}),
    ("t-flow/noted", {}),
    ("t-flow/undeclared", {"text": "x"}),
])
def test_emit_checks_declared_type_and_data(flow, in_project, type_, data):
    flow.start()
    with pytest.raises(api_types.EventError):
        journal.emit(type_, data)


def test_emit_and_read_outside_run_raise_no_run(flow, in_project):
    with pytest.raises(api_types.NoRun):
        journal.emit("t-flow/noted", {"text": "x"})
    with pytest.raises(api_types.NoRun):
        list(journal.read())


def test_emit_masks_secrets(flow, in_project, monkeypatch):
    monkeypatch.setenv("AH_FAKE_TOKEN", "s3cret-value")
    flow.start()
    journal.emit("t-flow/noted", {"text": "token s3cret-value"})
    assert "s3cret-value" not in json.dumps(list(journal.read(types=["t-flow/noted"])))


def test_store_and_text_round_trip(flow, in_project):
    flow.start()
    text = "line\n" * 5000
    ref = journal.store(text)
    assert ref["sha256"] == hashlib.sha256(text.encode("utf-8")).hexdigest()
    assert text.endswith(ref["tail"]) and len(ref["tail"]) < len(text)
    assert journal.text(ref) == text


def test_long_step_output_is_stored_by_reference(flow):
    flow.shell_workflow("t-loud", "python3 -c \"print('x' * 200000)\"")
    result = flow.ah("workflow", "run", "t-loud")
    assert "x" * 1000 not in result.out
    events = json.dumps(flow.events())
    assert "x" * 200000 not in events
    assert '"sha256"' in events


def test_full_output_is_kept_in_journal(flow, in_project):
    flow.start()
    result = process.run([sys.executable, "-c", "print('y' * 300000)"])
    assert len(result["output"]["tail"]) < 300000
    assert journal.text(result["output"]).strip() == "y" * 300000
