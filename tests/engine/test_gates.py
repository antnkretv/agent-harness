"""Gates in step acceptance and the gate step."""

from core.api import gates

PATTERN = r"(?P<file>[^:]+):(?P<line>\d+): (?P<message>.+)"
FAIL = "python3 -c \"import sys; sys.exit(1)\""


def test_off_entry_removes_workflow_gate_from_acceptance(flow):
    flow.config({"checks": {"t-flow/done-file": "off"}})
    flow.commit("off")
    assert flow.report(flow.start()).code == 0
    assert "t-flow/done-file" not in [d["gate"] for d in flow.data("engine/gate.finished")]


def test_gate_step_runs_gates_and_records_results(flow):
    flow.config({"checks": {"project/md": {"run": "true", "format": "exit-code", "paths": ["*.md"]}}})
    flow.commit("checks")
    flow.workflow("t-gate", {"steps": [{"id": "g", "uses": "gate", "with": {"id": "project/md"}}]})
    assert flow.ah("workflow", "run", "t-gate").code == 0
    assert flow.data("engine/gate.finished")[-1]["gate"] == "project/md"
    assert flow.events("engine/run.finished")


def test_check_assigned_to_step_joins_acceptance(flow):
    flow.config({"checks": {"project/never": {"run": FAIL, "format": "exit-code", "on": "work"}}})
    flow.commit("on")
    attempt = flow.start()
    flow.done()
    assert flow.report(attempt).code == 1
    assert flow.data("engine/agent.report.rejected")[-1]["gate"] == "project/never"


def test_baseline_failure_present_on_base_is_pre_existing(flow):
    old = "python3 -c \"import sys; print('a.py:1: old finding'); sys.exit(1)\""
    flow.config({"checks": {"project/always": {"run": old, "format": "pattern", "pattern": PATTERN,
                                               "on": "work", "baseline": True}}})
    flow.commit("baseline")
    flow.git("checkout", "-q", "-b", "task")
    attempt = flow.start()
    flow.done()
    assert flow.report(attempt).code == 0
    findings = [f for d in flow.data("engine/gate.finished") if d["gate"] == "project/always" for f in d.get("findings", [])]
    assert findings
    assert all(f["baselineState"] == "unchanged" for f in findings)


def test_gate_requiring_missing_hook_events_is_skipped(reads_gate):
    assert reads_gate.report(reads_gate.start("t-reads")).code == 0
    skipped = reads_gate.data("engine/gate.skipped")[-1]
    assert (skipped["gate"], skipped["step"], skipped["agent"]) == ("t-reads/reads", "work", "agents.fake")
    assert skipped["missing"] == ["file.read"]


def test_run_by_step_takes_gates_assigned_to_it(flow, in_project):
    flow.config({"checks": {"project/on-work": {"run": "true", "format": "exit-code", "on": "work"}}})
    flow.commit("checks")
    flow.start()
    assert "project/on-work" in [r["gate"] for r in gates.run(step="work")]
    assert "project/on-work" not in [r["gate"] for r in gates.run(step="prepare")]
