"""Gates in step acceptance and the gate step."""

import json

import pytest

from tests.engine.conftest import agent
from tests.engine.test_hooks import bound

PATTERN = r"(?P<file>[^:]+):(?P<line>\d+): (?P<message>.+)"
FAIL = "python3 -c \"import sys; sys.exit(1)\""


def test_off_entry_removes_workflow_gate_from_acceptance(flow):
    flow.config({"checks": {"t-flow.make/done-file": "off"}})
    flow.commit("off")
    assert flow.report(flow.start()).code == 0
    assert "t-flow.make/done-file" not in [d["gate"] for d in flow.data("engine/gate.finished")]


def test_gate_step_runs_gates_and_records_results(flow):
    flow.config({"checks": {"project/md": {"run": "true", "format": "exit-code", "paths": ["*.md"]}}})
    flow.commit("checks")
    flow.workflow("t-gate", {"main": [{"id": "g", "uses": "gate", "with": {"id": "project/md"}}]})
    assert flow.ah("workflow", "run", "t-gate").code == 0
    assert flow.data("engine/gate.finished")[-1]["gate"] == "project/md"
    assert flow.events("engine/run.finished")


def test_check_assigned_to_step_joins_acceptance(flow):
    flow.config({"checks": {"project/never": {"run": FAIL, "format": "exit-code", "on": "make"}}})
    flow.commit("on")
    attempt = flow.start()
    flow.done()
    assert flow.report(attempt).code == 1
    assert flow.data("engine/agent.report.rejected")[-1]["gate"] == "project/never"


def test_baseline_failure_present_on_base_is_pre_existing(flow):
    old = "python3 -c \"import sys; print('a.py:1: old finding'); sys.exit(1)\""
    flow.config({"checks": {"project/always": {"run": old, "format": "pattern", "pattern": PATTERN,
                                               "on": "make", "baseline": True}}})
    flow.commit("baseline")
    flow.git("checkout", "-q", "-b", "task")
    attempt = flow.start()
    flow.done()
    assert flow.report(attempt).code == 0
    findings = [f for d in flow.data("engine/gate.finished") if d["gate"] == "project/always" for f in d.get("findings", [])]
    assert findings
    assert all(f["baselineState"] == "unchanged" for f in findings)


def test_advice_of_a_gate_holds_neither_a_report_nor_a_step(flow):
    advice = {"ruleId": "t/one", "level": "note", "message": {"text": "could be shorter"}}
    flow.write("advice.json", json.dumps({"version": "2.1.0", "runs": [{"tool": {"driver": {"name": "t"}}, "results": [advice]}]}))
    flow.config({"checks": {"project/advice": {"run": "cat advice.json", "format": "sarif", "on": "make"}}})
    flow.workflow("t-advice", {"main": [{"id": "a", "uses": "shell", "with": {"run": "cat advice.json", "format": "sarif"}}]})
    flow.done()
    assert flow.report(flow.start()).code == 0
    assert advice in [found for gate in flow.data("engine/gate.finished") for found in gate.get("findings", [])]
    assert flow.ah("workflow", "run", "t-advice").code == 0


def test_rework_names_the_place_of_a_finding(flow):
    found = "python3 -c \"import sys; print('a.py:7: No type'); sys.exit(1)\""
    flow.config({"checks": {"project/types": {"run": found, "format": "pattern", "pattern": PATTERN, "on": "make"}}})
    flow.commit("types")
    attempt = flow.start()
    flow.done()
    rejected = flow.report(attempt)
    assert rejected.code == 1
    assert "a.py:7: No type" in rejected.out


def test_gate_requiring_missing_hook_events_is_skipped(reads_gate):
    assert reads_gate.report(reads_gate.start("t-reads")).code == 0
    skipped = reads_gate.data("engine/gate.skipped")[-1]
    assert (skipped["gate"], skipped["step"], skipped["agent"]) == ("t-reads.main/reads", "work", "agents.fake")
    assert (skipped["by"], skipped["missing"]) == ("agent", ["file.read"])


@pytest.mark.parametrize("mode, code", [("local", 1), ("none", 0)])
def test_condition_of_the_checks_lets_a_report_go_without_them(flow, mode, code):
    flow.config({"checks": {"project/never": {"run": FAIL, "format": "exit-code", "on": "main"}}})
    condition = '${{ .inputs.mode == "local" }}'
    work = agent("t-checks.main/work")
    flow.workflow("t-checks", {"main": {"inputs": {"mode": {"type": "string"}}, "steps": [
        {**work, "acceptance": [{"gate": "checks", "if": condition}]}]}}, [{"id": "main", "with": {"mode": mode}}])
    assert flow.report(flow.start("t-checks")).code == code
    skipped = [] if code else [{"by": "condition", "stage": "main", "step": "work", "gate": "checks", "reason": condition}]
    assert flow.data("engine/gate.skipped") == skipped


def test_gate_of_a_wrapped_step_gets_the_report_and_the_diff(wrapped):
    wrapped.git("checkout", "-q", "-b", "task")
    attempt = wrapped.start("t-wrap")
    wrapped.write("app.py", "x = 1\n")
    assert wrapped.report(attempt).code == 0
    given = json.loads((wrapped.root / ".fake" / "given.json").read_text(encoding="utf-8"))
    assert (given["stage"], given["step"], given["report"]["attempt"]) == ("main", "work", attempt)
    assert given["files"] == ["app.py"]


# Сессию называет хук. Агент, открытый до ah sync, хуков не шлет, и следов его работы в журнале не будет.
def test_gate_on_hook_events_is_skipped_until_a_hook_tells_the_session(reads_gate):
    reads_gate.manifest("agents.fake", capabilities={"hooks": {"events": {"file.read": ["file.read"]}}})
    assert reads_gate.report(reads_gate.start("t-reads")).code == 0
    [skipped] = reads_gate.data("engine/gate.skipped")
    assert (skipped["gate"], skipped["missing"]) == ("t-reads.main/reads", ["file.read"])
    assert reads_gate.report(bound(reads_gate, "t-reads")).code == 0
    assert [gate["gate"] for gate in reads_gate.data("engine/gate.finished")] == ["t-reads.main/reads"]
