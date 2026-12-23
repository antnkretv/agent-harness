"""Engine through the ah workflow commands; core events and schemas."""

import json
import subprocess
import threading
import time

import pytest

from engine.api import context, journal, workflows
from tests.engine.conftest import GIVEN_GATE, agent, echo

FAIL = "python3 -c \"import sys; sys.exit(1)\""


CHANGE = {"number": 7, "url": "https://x/7", "state": "open", "draft": False, "labels": [], "base": "main", "head": "task",
          "headSha": "0" * 40, "files": [], "body": "", "comments": [], "reviews": [], "threads": []}


def types(project):
    return [e["type"] for e in project.events()]


def steps(project, type_):
    return [e.get("step") for e in project.events(type_)]


def block(flow, limit=1):
    """Blocks t-flow on the iteration limit: the agent reports without done.txt until the limit."""
    flow.config({"engine": {"limits": {"maxIterations": limit, "sameFinding": 10}}})
    flow.commit("limit")
    attempt = flow.start()
    for _ in range(limit):
        flow.report(attempt)
        attempt = flow.attempt()
    return attempt


def wait_for(path, timeout=30):
    deadline = time.monotonic() + timeout
    while not path.exists():
        assert time.monotonic() < deadline, f"{path.name} did not appear"
        time.sleep(0.1)


def concurrently(*calls):
    results = []
    threads = [threading.Thread(target=lambda c=c: results.append(c())) for c in calls]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    return results


def test_run_to_end_writes_core_events_in_order(flow):
    attempt = flow.start()
    flow.done()
    assert flow.report(attempt).code == 0
    seen = [t for t in types(flow) if t.startswith(("engine/run.", "engine/step.")) or t == "t-flow/noted"]
    assert seen[0] == "engine/run.started"
    assert seen[-1] == "engine/run.finished"
    assert "t-flow/noted" in seen
    assert [d["uses"] for d in flow.data("engine/step.started")] == ["shell", "agent", "emit"]
    assert steps(flow, "engine/step.finished") == ["prepare", "work", "announce"]


def test_run_started_records_inputs_and_their_sources(flow):
    assert flow.ah("workflow", "run", "t-flow", "--note", "hello").code == 0
    data = flow.data("engine/run.started")[0]
    assert data["workflow"] == "t-flow"
    assert (data["inputs"]["note"], data["sources"]["note"]) == ("hello", "shell")


def test_input_default_comes_from_config(flow):
    flow.config({"workflows": {"t-flow": {"inputs": {"note": "preset"}}}})
    flow.commit("preset")
    assert flow.ah("workflow", "run", "t-flow").code == 0
    data = flow.data("engine/run.started")[0]
    assert (data["inputs"]["note"], data["sources"]["note"]) == ("preset", "config")


def test_next_prints_only_the_agent_task_with_attempt(flow):
    assert flow.ah("workflow", "run", "t-flow").code == 0
    result = flow.ah("workflow", "next")
    assert result.code == 0
    assert flow.attempt() in result.out
    assert "Do the work." in result.out
    assert "prepared" not in result.out


def test_agent_step_assigns_task_and_waits(flow):
    attempt = flow.start()
    assert flow.data("engine/agent.task.assigned")[-1] == {
        "attempt": attempt, "role": "developer", "mode": "session", "prompt": "t-flow.make/work"}
    assert flow.data("engine/step.waiting")[-1]["attempt"] == attempt


def test_failed_acceptance_returns_task(flow):
    attempt = flow.start()
    assert flow.report(attempt).code == 1
    assert flow.data("engine/agent.report.rejected")[-1]["gate"] == "t-flow.make/done-file"
    assert flow.data("engine/gate.finished")[-1]["status"] == "failure"
    assert "engine/run.finished" not in types(flow)


def test_accepted_report_moves_on(flow):
    attempt = flow.start()
    flow.done()
    assert flow.report(attempt).code == 0
    assert flow.data("engine/agent.report.accepted")[-1] == {"attempt": attempt}


def test_report_from_stdin(flow):
    attempt = flow.start()
    flow.done()
    assert flow.ah("workflow", "report", attempt, input=json.dumps({"attempt": attempt})).code == 0
    assert flow.data("engine/agent.report.accepted")


@pytest.mark.parametrize("fields", [
    {"unknown": 1},
    {"requirements": [{"id": 0, "status": "done", "evidence": []}]},
    {"requirements": [{"id": 1, "status": "maybe", "evidence": []}]},
    {"requirements": [{"id": 1, "status": "done", "evidence": [{"kind": "guess"}]}]},
    {"commit": "feat"},
    {"conflicts": [{"rule": {"path": "a"}}]},
])
def test_report_outside_step_report_schema_is_refused(flow, fields):
    attempt = flow.start()
    flow.done()
    assert flow.report(attempt, **fields).refused(2)
    assert "engine/agent.report.accepted" not in types(flow)


def test_report_without_attempt_is_refused(flow):
    attempt = flow.start()
    path = flow.write(".reports/empty.json", "{}")
    assert flow.ah("workflow", "report", attempt, "--file", str(path)).refused(2)


def test_report_for_stale_attempt_is_refused(flow):
    attempt = flow.start()
    flow.report(attempt)
    newer = flow.attempt()
    assert newer != attempt
    flow.done()
    assert flow.report(attempt).code != 0
    assert flow.report(newer).code == 0


def test_report_data_follows_contract_form(flow):
    flow.workflow("t-form", {"main": [
        agent("t-form.main/ask"),
        {"id": "route", "switch": [{"if": "${{ .steps.ask.output.verdict == \"go\" }}", "next": "end"}, {"next": "ask"}]},
    ]}, commit=False)
    flow.contract("t-form.main/ask", "  verdict: {type: \"enum[go, stop]\", description: Verdict}")
    flow.commit("form")
    attempt = flow.start("t-form")
    assert flow.report(attempt, data={"verdict": "maybe"}).refused(2)
    assert flow.report(attempt, data={"verdict": "go"}).code == 0
    assert flow.events("engine/run.finished")


def test_unknown_workflow_is_refused(flow):
    assert flow.ah("workflow", "run", "no-such-workflow").refused(2)


@pytest.mark.parametrize("bad", [
    [{"id": "a", "uses": "shell", "with": {"run": "true", "unknown": 1}}],
    [{"id": "a", "uses": "no.such-action"}],
    [{"id": "a", "uses": "shell", "with": {"run": "true"}, "next": "missing"}],
    [{"id": "a", "uses": "agent", "with": {"role": "developer", "prompt": "t-bad.main/a"}}],
    [{"id": "a", "uses": "shell", "with": {"run": "true"}, "if": "${{ .inputs.( }}"}],
    [{"id": "a", "uses": "gate", "with": {"id": "no-such/gate"}}],
    [],
])
def test_workflow_outside_schema_fails_before_first_step(flow, bad):
    flow.workflow("t-bad", {"main": bad})
    assert flow.ah("workflow", "run", "t-bad").refused(2)
    assert "engine/step.started" not in types(flow)


def test_shell_failure_without_on_failure_fails_run(flow):
    flow.shell_workflow("t-fail", FAIL)
    assert flow.ah("workflow", "run", "t-fail").code == 1
    assert flow.data("engine/step.failed")[-1]["status"] == "failure"
    assert flow.events("engine/run.failed")


def test_on_failure_branches(flow):
    flow.workflow("t-branch", {"main": [
        {"id": "a", "uses": "shell", "with": {"run": FAIL}, "onFailure": "b"},
        {"id": "skipped", "uses": "shell", "with": {"run": "true"}},
        {"id": "b", "uses": "shell", "with": {"run": "true"}},
    ]})
    assert flow.ah("workflow", "run", "t-branch").code == 0
    assert {"to": "b", "via": "onFailure"} in flow.data("engine/step.branched")
    assert "skipped" not in steps(flow, "engine/step.started")
    assert flow.events("engine/run.finished")


def test_error_is_retried_then_blocks(flow):
    flow.shell_workflow("t-retry", "no-such-program-xyz", retry=1)
    assert flow.ah("workflow", "run", "t-retry").code == 3
    assert flow.data("engine/step.retried")[0]["retry"] == 1
    blocked = flow.data("engine/run.blocked")[-1]
    assert blocked["cause"] == "error"
    assert "ah workflow resume" in blocked["resume"]
    nxt = flow.ah("workflow", "next")
    assert nxt.code == 1 and len(nxt.lines()) == 1


def test_iteration_limit_blocks_and_only_human_commands_leave(flow):
    attempt = block(flow, limit=2)
    assert flow.data("engine/run.blocked")[-1]["cause"] == "maxIterations"
    nxt = flow.ah("workflow", "next")
    assert nxt.code == 1
    assert len(nxt.lines()) == 1 and "ah workflow resume" in nxt.out
    flow.done()
    assert flow.report(attempt).code != 0
    assert "engine/agent.report.accepted" not in types(flow)


def test_same_finding_blocks_before_iteration_limit(flow):
    flow.config({"engine": {"limits": {"maxIterations": 10, "sameFinding": 2}}})
    flow.commit("limit")
    flow.report(flow.start())
    flow.report(flow.attempt())
    assert flow.data("engine/run.blocked")[-1]["cause"] == "sameFinding"


def test_resume_unblocks(flow):
    block(flow)
    assert flow.ah("workflow", "resume").code == 0
    assert flow.data("engine/run.unblocked")[-1] == {"command": "resume"}
    assert flow.data("engine/run.resumed")[-1] == {"by": "resume"}


def test_skip_needs_blocked_run_and_records_reason(flow):
    flow.start()
    assert flow.ah("workflow", "skip", "work", "--reason", "not blocked").code == 1
    flow.ah("workflow", "cancel", "--reason", "restart")
    block(flow)
    assert flow.ah("workflow", "skip", "work", "--reason", "manual check").code == 0
    assert flow.data("engine/step.skipped")[-1] == {"reason": "manual check"}
    assert flow.data("engine/run.unblocked")[-1] == {"command": "skip"}


def test_cancel_ends_run(flow):
    flow.start()
    assert flow.ah("workflow", "cancel", "--reason", "not needed").code == 0
    assert flow.data("engine/run.cancelled")[-1] == {"reason": "not needed"}
    assert flow.ah("workflow", "next").code != 0


def test_run_resumes_unfinished_run_of_task(flow):
    attempt = flow.start()
    started = len(flow.events("engine/run.started"))
    assert flow.ah("workflow", "run", "t-flow").code == 0
    assert len(flow.events("engine/run.started")) == started
    assert flow.attempt() == attempt
    assert flow.data("engine/run.resumed")[-1] == {"by": "run"}


def seen(project):
    return (project.root / "seen.txt").read_text(encoding="utf-8").split()


def test_accept_answers_waiting_step(accepting):
    assert accepting.ah("workflow", "run", "t-accept").code == 0
    assert accepting.data("engine/step.waiting")[-1]["event"] == "engine/human.reply"
    assert accepting.ah("workflow", "accept", "--changes", "rename").code == 0
    assert accepting.data("engine/human.reply")[-1] == {"accepted": False, "text": "rename", "source": "shell"}
    assert {"to": "draft", "via": "onFailure"} in accepting.data("engine/step.branched")
    assert accepting.ah("workflow", "accept").code == 0
    assert accepting.data("engine/human.reply")[-1] == {"accepted": True, "source": "shell"}
    assert accepting.events("engine/run.finished")


def test_accept_without_waiting_step_is_refused(flow):
    flow.start()
    assert flow.ah("workflow", "accept").refused(1)


def requirements_run(flow):
    flow.workflow("t-req", {"main": [agent("t-req.main/plan"), agent("t-req.main/work")]}, commit=False)
    flow.contract("t-req.main/plan", "  requirements: {type: \"list[Requirement]\", description: List}")
    flow.commit("req")
    requirement = {"id": 1, "text": "Add a file", "quote": "add a file", "status": "open"}
    assert flow.report(flow.start("t-req"), data={"requirements": [requirement]}).code == 0


def test_requirement_defer_and_drop(flow):
    requirements_run(flow)
    assert flow.ah("workflow", "requirement", "defer", "1", "--reason", "next PR").code == 0
    assert flow.ah("workflow", "requirement", "drop", "1", "--reason", "obsolete").code == 0
    assert flow.ah("workflow", "requirement", "defer", "7", "--reason", "none").code == 1


def given(flow):
    """What the engine gave the gate of the last report."""
    return json.loads((flow.root / ".fake" / "given.json").read_text(encoding="utf-8"))


def collecting(flow):
    """Workflow t-req whose place collects the requirements of the task on every visit and whose human may return it."""
    flow.write(".fake/.keep", "")
    flow.write(".ah/workflows/t-req/stages/main/gates/given.py", GIVEN_GATE)
    flow.workflow("t-req", {
        "main": {"gates": {"given": {"run": "gates/given.py", "format": "sarif"}}, "steps": [agent("t-req.main/plan", "t-req.main/given")]},
        "ask": [{"id": "reply", "uses": "wait", "with": {"event": "engine/human.reply"}},
                {"id": "verdict", "switch": [{"if": "${{ .steps.reply.output.accepted }}", "next": "end"}, {"next": "fail"}]}],
    }, [{"id": "main"}, {"id": "ask", "onFailure": "main"}], inputs={"text": {"type": "string", "default": ""}},
        task="${{ .inputs.text }}", commit=False)
    flow.contract("t-req.main/plan", "  requirements: {type: \"list[Requirement]\", description: List}")
    flow.commit("req")


def requirement(number, text):
    return {"id": number, "text": text, "quote": text, "status": "open"}


def test_repeated_report_edits_requirements_and_only_a_human_drops_them(flow):
    collecting(flow)
    first = [requirement(1, "one"), requirement(2, "two"), requirement(3, "three")]
    assert flow.report(flow.start("t-req"), data={"requirements": first}).code == 0
    assert flow.ah("workflow", "requirement", "drop", "3", "--reason", "obsolete").code == 0
    flow.ah("workflow", "accept", "--changes", "more")
    again = [requirement(1, "one more"), requirement(3, "three"), requirement(4, "four")]
    assert flow.report(flow.attempt(), data={"requirements": again}).code == 0
    assert [(found["id"], found["text"], found["status"]) for found in given(flow)["requirements"]] == [
        (1, "one more", "open"), (2, "two", "open"), (3, "three", "dropped"), (4, "four", "open")]


def test_task_text_reaches_the_step_and_its_gates(flow, in_project):
    collecting(flow)
    attempt = flow.start("t-req", "--text", "Add a file")
    assert context.current()["task"] == "Add a file"
    assert flow.report(attempt, data={"requirements": [requirement(1, "Add a file")]}).code == 0
    assert given(flow)["task"] == "Add a file"


def test_report_with_evidence_for_requirement(flow):
    requirements_run(flow)
    evidence = [{"kind": "quote", "quote": "add a file"}]
    assert flow.report(flow.attempt(), requirements=[{"id": 1, "status": "done", "evidence": evidence}]).code == 0


def test_one_engine_process_per_task_for_reports(flow):
    attempt = flow.start()
    flow.done()
    results = concurrently(lambda: flow.report(attempt), lambda: flow.report(attempt))
    assert min(r.code for r in results) == 0
    assert len(flow.events("engine/agent.report.accepted")) == 1


def test_one_engine_process_per_task_for_next(flow):
    flow.shell_workflow("t-once", "python3 -c \"import time; open('runs', 'a').write('x'); time.sleep(3)\"")
    run = subprocess.Popen(flow.machine.command("workflow", "run", "t-once"), cwd=flow.root, env=flow.machine.env())
    try:
        wait_for(flow.root / "runs")
        flow.ah("workflow", "next")
    finally:
        run.wait(timeout=60)
    assert (flow.root / "runs").read_text(encoding="utf-8") == "x"
    assert steps(flow, "engine/step.started").count("a") == 1


def test_lock_wait_timeout_cannot_check_now(flow):
    flow.config({"engine": {"limits": {"lockWait": 1}}})
    flow.shell_workflow("t-long", "python3 -c \"import time; open('runs', 'a').write('x'); time.sleep(6)\"")
    run = subprocess.Popen(flow.machine.command("workflow", "run", "t-long"), cwd=flow.root, env=flow.machine.env())
    try:
        wait_for(flow.root / "runs")
        assert flow.ah("workflow", "next").refused(3)
    finally:
        run.wait(timeout=60)
    assert steps(flow, "engine/step.started").count("a") == 1


def test_killed_step_is_repeated_by_next_call(flow):
    flow.write("slow.py", """\
        import os, time
        first = not os.path.exists("started")
        open("started", "w").close()
        if first:
            open("slow.pid", "w").write(str(os.getpid()))
            time.sleep(60)
        """)
    flow.shell_workflow("t-slow", "python3 slow.py")
    proc = subprocess.Popen(flow.machine.command("workflow", "run", "t-slow"), cwd=flow.root, env=flow.machine.env())
    try:
        wait_for(flow.root / "slow.pid")
    finally:
        proc.kill()
        proc.wait()
        pid = flow.root / "slow.pid"
        if pid.exists():
            subprocess.run(["kill", "-9", pid.read_text(encoding="utf-8")], check=False, capture_output=True)
    assert flow.ah("workflow", "next").code == 0
    assert steps(flow, "engine/step.started").count("a") == 2
    assert flow.events("engine/run.finished")


def stage_events(project, *names):
    """Events of places as (event, place) in the order of the journal."""
    found = project.events(*(f"engine/stage.{name}" for name in names or ("started", "finished", "failed", "skipped")))
    return [(event["type"].partition(".")[2], event["stage"]) for event in found]


def test_stages_share_run_and_journal_and_name_their_place(flow):
    attempt = flow.start()
    flow.done()
    assert flow.report(attempt).code == 0
    assert len({event["run"] for event in flow.events()}) == 1
    assert stage_events(flow) == [("started", "make"), ("finished", "make"), ("started", "tell"), ("finished", "tell")]
    assert [event["stage"] for event in flow.events("engine/step.started")] == ["make", "make", "tell"]
    assert {event["workflow"] for event in flow.events("engine/stage.started")} == {"t-flow"}


TAKES = {"inputs": {"value": {"type": "string", "default": "default"}}, "steps": echo("${{ .inputs.value }}")}
GIVES = {"outputs": {"word": "${{ .inputs.word }}"}, "inputs": {"word": {"type": "string", "default": "given"}},
         "steps": [{"id": "a", "uses": "shell", "with": {"run": "true"}}]}


def test_output_of_a_stage_reaches_the_input_of_another(flow):
    flow.workflow("t-data", {"gives": GIVES, "takes": TAKES}, [
        {"id": "gives"}, {"id": "takes", "with": {"value": "${{ .stages.gives.output.word }}"}}],
        outputs={"word": "${{ .stages.gives.output.word }}"})
    assert flow.ah("workflow", "run", "t-data").code == 0
    assert seen(flow) == ["given"]
    assert flow.data("engine/stage.finished")[0] == {"output": {"word": "given"}}
    assert flow.data("engine/run.finished") == [{"output": {"word": "given"}}]


def test_one_stage_stands_in_two_places(flow):
    flow.workflow("t-twice", {"takes": TAKES}, [{"id": "first", "stage": "takes", "with": {"value": "one"}},
                                                {"id": "second", "stage": "takes", "with": {"value": "two"}}])
    assert flow.ah("workflow", "run", "t-twice").code == 0
    assert seen(flow) == ["one", "two"]
    assert stage_events(flow, "finished") == [("finished", "first"), ("finished", "second")]


def test_skipped_place_gives_null_and_the_input_its_default(flow):
    flow.workflow("t-null", {"gives": GIVES, "takes": TAKES}, [
        {"id": "gives", "if": "${{ .run.id == \"\" }}"}, {"id": "takes", "with": {"value": "${{ .stages.gives.output.word }}"}}])
    assert flow.ah("workflow", "run", "t-null").code == 0
    assert seen(flow) == ["default"]
    assert [data["by"] for data in flow.data("engine/stage.skipped")] == ["condition"]


def test_findings_of_a_human_reach_the_stage_that_did_the_work(accepting):
    assert accepting.ah("workflow", "run", "t-accept").code == 0
    accepting.ah("workflow", "accept", "--changes", "shorter")
    assert seen(accepting) == ["none", "shorter"]
    assert stage_events(accepting, "failed") == [("failed", "draft-ask")]
    assert [data["iteration"] for data in accepting.data("engine/stage.started")] == [1, 1, 2, 2]


def test_replies_limit_counts_answers_of_a_human(accepting):
    assert accepting.ah("workflow", "run", "t-accept", "--replies", "2").code == 0
    for text in ("one", "two"):
        assert not accepting.events("engine/run.blocked")
        accepting.ah("workflow", "accept", "--changes", text)
    assert accepting.data("engine/run.blocked")[-1]["cause"] == "maxIterations"
    assert seen(accepting) == ["none", "one"]


@pytest.mark.parametrize("passes_at, ended", [(5, "engine/run.finished"), (6, "engine/run.blocked")])
def test_round_limit_gives_that_many_rounds_of_two_places(flow, passes_at, ended):
    limit = {"maxIterations": "${{ .inputs.rounds }}"}
    flow.workflow("t-loop", {
        "check": [{"id": "count", "uses": "shell", "with": {
            "run": f"echo x >> rounds.log; test $(wc -l < rounds.log) -ge {passes_at}"}}],
        "repair": [{"id": "a", "uses": "shell", "with": {"run": "true"}}],
    }, [{"id": "check", **limit, "onFailure": "repair", "next": "end"}, {"id": "repair", **limit, "next": "check"}],
        inputs={"rounds": {"type": "string", "default": "5"}})
    flow.ah("workflow", "run", "t-loop")
    assert flow.events(ended)
    assert stage_events(flow, "started").count(("started", "check")) == 5


@pytest.mark.parametrize("target, code, ended", [("end", 0, "engine/run.finished"), ("fail", 1, "engine/run.failed")])
def test_place_ends_the_run(flow, target, code, ended):
    flow.workflow("t-end", {"first": echo("one"), "last": echo("two")}, [{"id": "first", "next": target}, {"id": "last"}])
    assert flow.ah("workflow", "run", "t-end").code == code
    assert flow.events(ended)
    assert seen(flow) == ["one"]


@pytest.mark.parametrize("target, status", [("end", "finished"), ("fail", "failed")])
def test_step_ends_the_stage(flow, target, status):
    flow.workflow("t-step", {"first": [{**echo("one")[0], "next": target}, {**echo("never")[0], "id": "never"}], "last": echo("two")},
                  [{"id": "first", "onFailure": "last"}, {"id": "last"}])
    assert flow.ah("workflow", "run", "t-step").code == 0
    assert stage_events(flow, status)[0] == (status, "first")
    assert seen(flow) == ["one", "two"]


def write(name, **fields):
    """Step or stage step that appends its id to seen.txt."""
    return {**echo(name)[0], "id": name, **fields}


def test_transitions_of_a_skipped_step_do_not_act(flow):
    flow.workflow("t-off", {"main": [write("a", **{"if": "${{ .run.id == \"\" }}"}, next="c", onFailure="c"), write("b"), write("c")]})
    assert flow.ah("workflow", "run", "t-off").code == 0
    assert seen(flow) == ["b", "c"]


def test_skipped_place_goes_to_its_next(flow):
    flow.workflow("t-off", {name: echo(name) for name in "abc"}, [
        {"id": "a", "if": "${{ .run.id == \"\" }}", "next": "c"}, {"id": "b"}, {"id": "c"}])
    assert flow.ah("workflow", "run", "t-off").code == 0
    assert seen(flow) == ["c"]


# В X входят через before.X, успех X идет через after.X к его next, а падение X и его пропуск вставки after минуют.
WAYS = [
    ({"next": "c"}, ["a", "after-a", "before-c", "c"]),
    ({"with": {"run": "echo a >> seen.txt; exit 1"}, "next": "b", "onFailure": "c"}, ["a", "before-c", "c"]),
    ({"if": "${{ .run.id == \"\" }}"}, ["b", "before-c", "c"]),
]


@pytest.mark.parametrize("fields, expected", WAYS, ids=["success", "failure", "skip"])
def test_transitions_of_steps_go_through_the_inserts_of_the_project(flow, fields, expected):
    flow.workflow("t-ways", {"main": [{**write("a"), **fields}, write("b"), write("c")]}, commit=False)
    flow.config({"workflows": {"t-ways": {"stages": {"main": {
        "before": {"c": [write("before-c")]}, "after": {"a": [write("after-a")]}}}}}})
    flow.commit("ways")
    assert flow.ah("workflow", "run", "t-ways").code == 0
    assert seen(flow) == expected


@pytest.mark.parametrize("fields, expected", WAYS, ids=["success", "failure", "skip"])
def test_transitions_of_places_go_through_the_inserts_of_the_project(flow, fields, expected):
    place = {"id": "a", **{key: value for key, value in fields.items() if key != "with"}}
    stages = {name: [write(name)] for name in ("a", "b", "c", "before-c", "after-a")}
    stages["a"][0]["with"] = fields.get("with", stages["a"][0]["with"])
    flow.workflow("t-ways", stages, [place, {"id": "b"}, {"id": "c"}], commit=False)
    flow.config({"workflows": {"t-ways": {"before": {"c": [{"id": "before-c"}]}, "after": {"a": [{"id": "after-a"}]}}}})
    flow.commit("ways")
    assert flow.ah("workflow", "run", "t-ways").code == 0
    assert seen(flow) == expected


def test_failed_place_gives_its_step_and_reason_after_their_handling(flow):
    flow.workflow("t-cause", {
        "breaks": [{"id": "deploy", "uses": "shell", "with": {"run": FAIL}, "onFailure": "tidy"}, write("tidy", next="fail")],
        "tells": {"inputs": {"step": {"type": "string"}, "reason": {"type": "string"}}, "steps": echo("${{ .inputs.step }}")},
    }, [{"id": "breaks", "onFailure": "tells"}, {"id": "tells", "with": {
        "step": "${{ .stages.breaks.step }}", "reason": "${{ .stages.breaks.reason }}"}}])
    assert flow.ah("workflow", "run", "t-cause").code == 0
    assert seen(flow) == ["tidy", "deploy"]
    [failed] = flow.data("engine/stage.failed")
    assert failed["step"] == "deploy" and failed["reason"]


def test_return_to_an_earlier_place_brings_its_new_output_to_the_others(flow):
    flow.reply("git.fake", "get-change", {"status": "success", "data": {**CHANGE, "body": "old"}})
    flow.workflow("t-again", {
        "reads": {"outputs": {"task": "${{ .steps.read.output.body }}"}, "steps": [
            {"id": "read", "uses": "git.get-change", "with": {"number": 7}}]},
        "works": TAKES,
        "compares": {"inputs": {"task": {"type": "string"}}, "steps": [
            {"id": "edit", "uses": "shell", "with": {"run": "sed -i s/old/new/ .fake/git.fake.get-change.json"}},
            {"id": "same", "switch": [{"if": "${{ .inputs.task != \"new\" }}", "next": "fail"}]}]},
    }, [{"id": "reads"}, {"id": "works", "with": {"value": "${{ .stages.reads.output.task }}"}},
        {"id": "compares", "with": {"task": "${{ .stages.reads.output.task }}"}, "onFailure": "reads"}])
    assert flow.ah("workflow", "run", "t-again").code == 0
    assert seen(flow) == ["old", "new"]


@pytest.mark.parametrize("condition, expected", [
    ("${{ .stages.gives == null }}", ["b"]), ("${{ .stages.gives.output.count == null || .stages.gives.output.count < 3 }}", ["a", "b"]),
    ("${{ .stages.gives.output.count != null }}", ["b"]), ("${{ .stages.gives.output.word == \"\" }}", ["b"]),
])
def test_null_equals_only_null_in_a_condition(flow, condition, expected):
    gives = {"outputs": {"word": "${{ .steps.write.output.word }}", "count": "${{ .steps.write.output.count }}"}, "steps": echo("never")}
    flow.workflow("t-null", {"gives": gives, "a": echo("a"), "b": echo("b")}, [
        {"id": "gives", "if": "${{ .run.id == \"\" }}"}, {"id": "a", "if": condition}, {"id": "b"}])
    assert flow.ah("workflow", "run", "t-null").code == 0
    assert seen(flow) == expected


def test_shell_command_gets_the_environment_of_its_step(flow):
    flow.workflow("t-env", {"main": {"inputs": {"mode": {"type": "string", "default": "dry"}}, "steps": [
        {"id": "a", "uses": "shell", "with": {"run": "echo $AH_MODE >> seen.txt", "env": {"AH_MODE": "${{ .inputs.mode }}"}}}]}})
    assert flow.ah("workflow", "run", "t-env").code == 0
    assert seen(flow) == ["dry"]


@pytest.mark.parametrize("args, number", [((), 0), (("--change", "7"), 7)])
def test_integer_input_keeps_its_type_up_to_the_event(flow, args, number):
    flow.workflow("t-int", {"tell": {"inputs": {"change": {"type": "integer", "default": 0}}, "steps": [
        {"id": "a", "uses": "emit", "with": {"type": "t-int/told", "data": {"change": "${{ .inputs.change }}"}}}]}},
        [{"id": "tell", "with": {"change": "${{ .inputs.change }}"}}], inputs={"change": {"type": "integer", "default": 0}},
        events={"told": {"version": 1, "data": {"change": "int"}}})
    assert flow.ah("workflow", "run", "t-int", *args).code == 0
    assert flow.data("t-int/told") == [{"change": number}]


def optional(flow):
    """Workflow with a required place, two places of one optional stage and an optional place of its own."""
    flow.workflow("t-skip", {"must": echo("must"), "may": echo("may"), "asks": echo("asks")}, [
        {"id": "must"}, {"id": "must-asks", "stage": "asks", "optional": True}, {"id": "may", "optional": True},
        {"id": "may-asks", "stage": "asks", "optional": True}])


@pytest.mark.parametrize("skip, left", [
    ("asks", ["must", "may"]), ("may-asks", ["must", "asks", "may"]), ("may,must-asks", ["must", "asks"])])
def test_skip_names_a_place_or_a_stage_in_all_its_places(flow, skip, left):
    optional(flow)
    assert flow.ah("workflow", "run", "t-skip", "--skip", skip).code == 0
    assert seen(flow) == left
    skipped = flow.events("engine/stage.skipped")
    assert len(skipped) == 4 - len(left)
    assert {event["data"]["by"] for event in skipped} == {"flag"}
    assert flow.data("engine/run.started")[0]["skip"] == [event["stage"] for event in skipped]


@pytest.mark.parametrize("skip, named", [("must", "must"), ("may,no-such", "no-such")])
def test_skip_of_a_required_or_unknown_place_is_refused(flow, skip, named):
    optional(flow)
    result = flow.ah("workflow", "run", "t-skip", "--skip", skip)
    assert result.refused(2)
    assert named in result.err


def test_place_off_in_the_config_is_skipped(flow):
    optional(flow)
    flow.config({"workflows": {"t-skip": {"stages": {"may": {"enabled": False}}}}})
    flow.commit("off")
    assert flow.ah("workflow", "run", "t-skip").code == 0
    assert seen(flow) == ["must", "asks", "asks"]
    assert [data["by"] for data in flow.data("engine/stage.skipped")] == ["config"]


def test_unattended_run_skips_places_that_need_a_human(accepting, in_project):
    assert workflows.start("t-accept", {}, attended=False) == "succeeded"
    assert stage_events(accepting) == [("started", "draft"), ("finished", "draft"), ("skipped", "draft-ask")]


NEEDS = {"inputs": {"word": {"type": "string"}, "tail": {"type": "string", "default": "end"}},
         "outputs": {"word": "${{ .inputs.word }}"}, "steps": echo("${{ .inputs.word }} ${{ .inputs.tail }}")}


def one_stage(flow):
    """Workflow whose place needs takes a required input from another place."""
    flow.workflow("t-one", {"gives": GIVES, "needs": NEEDS}, [
        {"id": "gives"}, {"id": "needs", "with": {"word": "${{ .stages.gives.output.word }}"}}])


def test_run_of_one_stage_takes_its_inputs_and_ends_with_it(flow):
    one_stage(flow)
    assert flow.ah("workflow", "run", "t-one", "--stage", "needs", "--word", "flag").code == 0
    assert seen(flow) == ["flag", "end"]
    assert stage_events(flow) == [("started", "needs"), ("finished", "needs")]
    assert flow.data("engine/run.started")[0]["stage"] == "needs"
    assert flow.data("engine/run.finished") == [{"output": {"word": "flag"}}]


@pytest.mark.parametrize("args, named", [(("needs",), "--word"), (("no-such",), "no-such"), (("gives", "--tail", "x"), "--tail")])
def test_run_of_one_stage_refuses_what_it_cannot_take(flow, args, named):
    one_stage(flow)
    result = flow.ah("workflow", "run", "t-one", "--stage", *args)
    assert result.refused(2)
    assert named in result.err


def test_run_started_records_the_version_of_the_workflow(flow):
    flow.start()
    assert flow.data("engine/run.started")[0]["version"] == 1


def test_emit_of_undeclared_event_fails_before_first_step(flow):
    flow.workflow("t-emit", {"main": [{"id": "a", "uses": "emit", "with": {"type": "t-emit/undeclared", "data": {}}}]})
    assert flow.ah("workflow", "run", "t-emit").refused(2)


def test_wait_asks_an_action_until_the_condition_holds(flow):
    flow.reply("git.fake", "get-change", {"status": "success", "data": CHANGE})
    flow.workflow("t-merge", {"main": [{"id": "hold", "uses": "wait", "with": {
        "action": "git.get-change", "input": {"number": 7}, "if": "${{ .last.output.state == \"merged\" }}"}}]})
    assert flow.ah("workflow", "run", "t-merge").code == 0
    assert not flow.events("engine/run.finished")
    flow.reply("git.fake", "get-change", {"status": "success", "data": {**CHANGE, "state": "merged"}})
    assert flow.ah("workflow", "next").code == 0
    assert flow.events("engine/run.finished")


def test_wait_ends_on_matching_event(flow, in_project):
    flow.workflow("t-wait", {"main": {
        "events": {"ping": {"version": 1, "data": {"n": "int"}}},
        "steps": [{"id": "hold", "uses": "wait", "with": {"event": "t-wait.main/ping", "if": "${{ .last.output.n > 1 }}"}}],
    }})
    assert flow.ah("workflow", "run", "t-wait").code == 0
    assert flow.data("engine/step.waiting")[-1]["event"] == "t-wait.main/ping"
    journal.emit("t-wait.main/ping", {"n": 1})
    assert flow.ah("workflow", "next").code == 0
    assert not flow.events("engine/run.finished")
    journal.emit("t-wait.main/ping", {"n": 2})
    assert flow.ah("workflow", "next").code == 0
    assert flow.events("engine/run.finished")


def test_headless_role_outside_ci_is_refused(flow):
    flow.config({"roles": {"developer": {"mode": "headless"}}})
    flow.commit("headless")
    assert flow.ah("workflow", "run", "t-flow").refused(2)
