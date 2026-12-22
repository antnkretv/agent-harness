"""core.api.gates, ah gate, project checks and gate step; gate output formats."""

import json

import pytest

from core.api import gates

SARIF = {
    "version": "2.1.0",
    "runs": [{"tool": {"driver": {"name": "t"}}, "results": [
        {"ruleId": "t/one", "level": "error", "message": {"text": "bad"},
         "locations": [{"physicalLocation": {"artifactLocation": {"uri": "a.py"}, "region": {"startLine": 3}}}]},
    ]}],
}
JUNIT = """<?xml version="1.0"?>
<testsuite name="s" tests="2" failures="1">
  <testcase classname="c" name="ok"/>
  <testcase classname="c" name="broken"><failure message="expected 1">trace</failure></testcase>
</testsuite>
"""
PATTERN = r"(?P<file>[^:]+):(?P<line>\d+): (?P<message>.+)"
FAIL = "python3 -c \"import sys; sys.exit(1)\""
EMPTY = {"sarif": json.dumps({"version": "2.1.0", "runs": [{"tool": {"driver": {"name": "t"}}, "results": []}]}),
         "junit": '<testsuite name="s" tests="1" failures="0"><testcase name="ok"/></testsuite>'}


@pytest.mark.parametrize("fmt", ["exit-code", "lines", "pattern", "sarif", "junit"])
def test_zero_exit_with_empty_output_passes(fmt):
    pattern = PATTERN if fmt == "pattern" else None
    assert gates.parse("project/x", fmt, EMPTY.get(fmt, ""), 0, pattern=pattern) == {"gate": "project/x", "status": "success"}


def test_exit_code_failure_is_one_finding_with_output_tail():
    result = gates.parse("project/x", "exit-code", "first\nlast line\n", 1)
    assert result["status"] == "failure"
    assert len(result["findings"]) == 1
    finding = result["findings"][0]
    assert finding["ruleId"] == "project/x"
    assert "last line" in finding["message"]["text"]


def test_lines_every_non_empty_line_is_finding():
    result = gates.parse("project/x", "lines", "one\n\ntwo\n", 1)
    assert [f["message"]["text"] for f in result["findings"]] == ["one", "two"]


def test_lines_with_zero_exit_and_output_still_finds():
    assert gates.parse("project/x", "lines", "leftover\n", 0)["status"] == "failure"


def test_pattern_groups_give_file_line_message():
    result = gates.parse("project/x", "pattern", "src/a.py:12: unused import\nnoise\n", 1, pattern=PATTERN)
    [finding] = result["findings"]
    assert finding["message"]["text"] == "unused import"
    location = finding["locations"][0]["physicalLocation"]
    assert location["artifactLocation"]["uri"] == "src/a.py"
    assert location["region"]["startLine"] == 12


def test_sarif_results_are_taken_as_findings():
    [finding] = gates.parse("project/x", "sarif", json.dumps(SARIF), 1)["findings"]
    assert finding["message"]["text"] == "bad"
    assert finding["locations"][0]["physicalLocation"]["region"]["startLine"] == 3


def test_junit_failed_tests_are_findings():
    [finding] = gates.parse("project/x", "junit", JUNIT, 1)["findings"]
    assert "broken" in finding["message"]["text"]


@pytest.mark.parametrize("code", [126, 127])
def test_tool_not_started_is_error_not_finding(code):
    result = gates.parse("project/x", "exit-code", "not found", code)
    assert result["status"] == "error"
    assert result["cause"]


def test_unreadable_report_is_error():
    assert gates.parse("project/x", "sarif", "not json", 1)["status"] == "error"


def checks(project, **extra):
    project.config({"checks": {
        "project/py": {"run": FAIL, "format": "exit-code", "paths": ["*.py"]},
        "project/md": {"run": "true", "format": "exit-code", "paths": ["*.md"]},
        **extra,
    }})
    project.commit("checks")
    project.git("checkout", "-q", "-b", "task")


def test_run_selects_enabled_gates_by_changed_paths(in_project):
    checks(in_project)
    in_project.write("a.py", "x = 1\n")
    results = gates.run()
    assert [r["gate"] for r in results] == ["project/py"]
    assert results[0]["status"] == "failure"


def test_run_by_ids_and_files(in_project):
    checks(in_project)
    results = gates.run(["project/md"], files=["README.md"])
    assert [(r["gate"], r["status"]) for r in results] == [("project/md", "success")]


def test_run_ci_takes_only_gates_with_ci_field(in_project):
    checks(in_project, **{"project/ci": {"run": "true", "format": "exit-code", "ci": True}})
    in_project.write("a.py", "x = 1\n")
    assert [r["gate"] for r in gates.run(ci=True)] == ["project/ci"]


def test_run_by_step_takes_gates_assigned_to_it(flow, in_project):
    checks(flow, **{"project/on-work": {"run": "true", "format": "exit-code", "on": "work"}})
    flow.start()
    assert "project/on-work" in [r["gate"] for r in gates.run(step="work")]
    assert "project/on-work" not in [r["gate"] for r in gates.run(step="prepare")]


def test_off_entry_removes_workflow_gate_from_acceptance(flow):
    flow.config({"checks": {"t-flow/done-file": "off"}})
    flow.commit("off")
    assert flow.report(flow.start()).code == 0
    assert "t-flow/done-file" not in [d["gate"] for d in flow.data("core/gate.finished")]


def test_gate_command_exit_codes(project):
    checks(project)
    assert project.ah("gate", "project/md").code == 0
    failed = project.ah("gate", "project/py")
    assert failed.code == 1
    assert failed.lines()


def test_gate_command_tool_not_started_is_exit_3(project):
    checks(project, **{"project/gone": {"run": "no-such-program-xyz", "format": "exit-code"}})
    assert project.ah("gate", "project/gone").code == 3


def test_gate_command_unknown_id_is_invalid(project):
    checks(project)
    assert project.ah("gate", "project/none").refused(2)


def test_gate_output_goes_to_journal_not_console(project):
    checks(project, **{"project/loud": {"run": "python3 -c \"import sys; print('x' * 50000); sys.exit(1)\"",
                                        "format": "exit-code"}})
    result = project.ah("gate", "project/loud")
    assert result.code == 1
    assert result.lines()
    assert "x" * 1000 not in result.out + result.err


def test_gate_step_runs_gates_and_records_results(flow):
    checks(flow)
    flow.workflow("t-gate", {"steps": [{"id": "g", "uses": "gate", "with": {"id": "project/md"}}]})
    assert flow.ah("workflow", "run", "t-gate").code == 0
    assert flow.data("core/gate.finished")[-1]["gate"] == "project/md"
    assert flow.events("core/run.finished")


def test_check_assigned_to_step_joins_acceptance(flow):
    flow.config({"checks": {"project/never": {"run": FAIL, "format": "exit-code", "on": "work"}}})
    flow.commit("on")
    attempt = flow.start()
    flow.done()
    assert flow.report(attempt).code == 1
    assert flow.data("core/agent.report.rejected")[-1]["gate"] == "project/never"


def test_baseline_failure_present_on_base_is_pre_existing(flow):
    old = "python3 -c \"import sys; print('a.py:1: old finding'); sys.exit(1)\""
    flow.config({"checks": {"project/always": {"run": old, "format": "pattern", "pattern": PATTERN,
                                               "on": "work", "baseline": True}}})
    flow.commit("baseline")
    flow.git("checkout", "-q", "-b", "task")
    attempt = flow.start()
    flow.done()
    assert flow.report(attempt).code == 0
    findings = [f for d in flow.data("core/gate.finished") if d["gate"] == "project/always" for f in d.get("findings", [])]
    assert findings
    assert all(f["baselineState"] == "unchanged" for f in findings)


def test_gate_requiring_missing_hook_events_is_skipped(reads_gate):
    assert reads_gate.report(reads_gate.start("t-reads")).code == 0
    skipped = reads_gate.data("core/gate.skipped")[-1]
    assert (skipped["gate"], skipped["step"], skipped["agent"]) == ("t-reads/reads", "work", "agents.fake")
    assert skipped["missing"] == ["file.read"]
