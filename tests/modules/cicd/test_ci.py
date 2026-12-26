"""ah cicd ci: a run of a triggers row by the event of a CI job."""

import pytest

from tests.engine.conftest import FLOW

LABEL = {"on": "label", "label": "run-review", "workflow": "t-talk"}
LABELED = {"on": "label", "label": "run-review", "issue": "7"}
MENTION = {"on": "mention", "workflow": "t-talk"}
MENTIONED = {"on": "mention", "mention": "@fake", "comment": "c1", "issue": "7"}
DISPATCHED = {"on": "dispatch", "row": "row", "inputs": {"change": "12", "comment": "c1"}}
MANUAL = {"on": "manual", "inputs": {"change": "12", "comment": "c1", "alert": "a1"}}


# Входов issue и alert у t-talk нет.
@pytest.mark.parametrize("row, event, inputs", [
    (LABEL, LABELED, {"change": 12, "comment": ""}),
    (MENTION, MENTIONED, {"change": 12, "comment": "c1"}),
    ({"on": "manual", "workflow": "t-talk"}, MANUAL, {"change": 12, "comment": "c1"}),
    ({"on": "event", "event": "t-flow/noted", "workflow": "t-talk"}, DISPATCHED, {"change": 12, "comment": "c1"}),
    ({"on": "schedule", "workflow": "t-talk"}, DISPATCHED, {"change": 12, "comment": "c1"}),
    ({**MENTION, "with": {"comment": "c2"}}, MENTIONED, {"change": 12, "comment": "c2"}),
])
def test_event_gives_the_inputs_the_workflow_declares(talk, row, event, inputs):
    talk.configure({"row": row})
    talk.job(change=12, event=event)
    result = talk.ci("ci", "row")
    assert result.code == 0, result.err or result.out
    [started] = talk.runs()
    assert started["inputs"] == inputs


def test_row_of_a_stage_gives_its_inputs_and_the_data_it_reads(talk):
    talk.configure({"row": {**MENTION, "stage": "extra", "with": {"depth": 2}}})
    talk.job(change=12, event=MENTIONED)
    assert talk.ci("ci", "row").code == 0
    [started] = talk.runs()
    assert started["stage"] == "extra"
    assert started["data"] == {"change": 12}
    assert started["inputs"]["depth"] == 2


def test_row_names_its_workflow_and_the_places_to_skip(talk):
    talk.configure({"t-talk": {"on": "schedule", "skip": ["main"]}})
    talk.job(event={"on": "schedule"})
    assert talk.ci("ci", "t-talk").code == 0
    assert (talk.root / "seen.txt").read_text(encoding="utf-8").split() == ["extra"]


@pytest.mark.parametrize("row, job", [
    (LABEL, {"event": {**LABELED, "label": "bug"}}),
    (LABEL, {"event": MENTIONED}),
    (MENTION, {"event": {**MENTIONED, "mention": "@other"}}),
    ({"on": "event", "event": "t-note/noted", "workflow": "t-talk"}, {"event": {**DISPATCHED, "row": "other"}}),
    ({"on": "event", "event": "t-note/noted", "workflow": "t-talk"}, {"event": MANUAL}),
    ({"on": "manual", "workflow": "t-talk"}, {"event": {**DISPATCHED, "row": "other"}}),
    (LABEL, {"event": LABELED, "labels": ["run-review"]}),
])
def test_foreign_event_and_pr_without_the_label_are_skipped(talk, row, job):
    talk.configure({"row": row})
    talk.job(change=12, **job)
    assert talk.ci("ci", "row").code == 0
    assert not talk.runs()


# У задачи меток PR нет.
def test_mention_in_an_issue_needs_no_label(talk):
    talk.configure({"row": MENTION})
    talk.job(labels=[], event=MENTIONED)
    assert talk.ci("ci", "row").code == 0
    assert talk.runs()


# Без настройки agent двух агентов движок не различит.
def test_roles_go_headless_with_the_agent_of_ci(talk):
    talk.workflow("t-flow", **FLOW)
    talk.configure({"t-flow": {"on": "schedule"}}, agent="second",
                   agents=[{"path": str(talk.fake(name))} for name in ("agents.fake", "agents.second")])
    talk.job(event={"on": "schedule"})
    talk.ci("ci", "t-flow")
    [request] = talk.requests("agents.second", "run")
    assert request["context"]["source"] == "ci:nightly"


# Ждет человека или CI следующее событие, а не задание; повтор задания ведет тот же запуск.
def test_waiting_run_ends_the_job_and_its_repeat_goes_on(talk):
    talk.workflow("t-hold", {"main": [{"id": "hold", "uses": "wait", "with": {"event": "engine/human.reply"}}]})
    talk.configure({"t-hold": {"on": "schedule"}})
    talk.job(event={"on": "schedule"})
    assert [talk.ci("ci", "t-hold").code for _ in range(2)] == [0, 0]
    assert len(talk.runs()) == 1


def test_failed_run_fails_the_job(talk):
    talk.shell_workflow("t-fail", "exit 1")
    talk.configure({"t-fail": {"on": "schedule"}})
    talk.job(event={"on": "schedule"})
    assert talk.ci("ci", "t-fail").code == 1


def test_every_app_is_prepared_by_its_stack(talk):
    talk.configure({"t-talk": {"on": "schedule"}}, stack=[{"path": str(talk.fake(name)), "dir": name} for name in ("stack.fake", "stack.second")])
    talk.job(event={"on": "schedule"})
    assert talk.ci("ci", "t-talk").code == 0
    for name in ("fake", "second"):
        assert talk.asked(f"stack.{name}", "prepare") == [{"app": {"dir": f"stack.{name}", "use": name}, "ci": True}]


def test_failed_preparation_starts_no_run(talk):
    talk.configure({"t-talk": {"on": "schedule"}}, stack=[{"path": str(talk.fake("stack.fake")), "dir": "."}])
    talk.job(event={"on": "schedule"})
    talk.reply("stack.fake", "prepare", {"status": "error", "cause": "no network"})
    assert talk.ci("ci", "t-talk").refused(3)
    assert not talk.runs()


# Недоверенное задание исполняет код PR.
def test_untrusted_job_is_refused(talk):
    talk.configure({"t-talk": {"on": "schedule"}})
    talk.job(trusted=False, event={"on": "schedule"})
    assert talk.ci("ci", "t-talk").refused(3)
    assert not talk.runs()


def test_unknown_row_is_refused(talk):
    talk.configure({"t-talk": {"on": "schedule"}})
    result = talk.ci("ci", "no-such")
    assert result.refused(3)
    assert "no-such" in result.err and "t-talk" in result.err
