"""Gates: core.api.gates, ah gate, project checks and output formats."""

import json

import pytest

from core.api import gates
from core.config import current
from core.gates import gates as runner
from core.registry.declarations import Owner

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


def test_run_by_label_takes_only_gates_that_have_it(in_project):
    ok = {"run": "true", "format": "exit-code"}
    checks(in_project, **{"project/one": {**ok, "on": "late"}, "project/two": {**ok, "on": ["early", "late"]},
                          "project/other": {**ok, "on": ["early"]}})
    in_project.write("a.py", "x = 1\n")
    assert [r["gate"] for r in gates.run(on="late")] == ["project/one", "project/two"]
    assert len(gates.run()) == 4


def test_caller_adds_fields_and_params_to_the_input_of_a_python_gate(in_project, monkeypatch):
    in_project.write("probe/seen.py", """\
        def gate(given):
            given.pop("base")
            return {"gate": given["gate"], "status": "error", "cause": repr(sorted(given.items()))}
        """)
    params = {"depth": {"type": "int", "default": 1}, "skill": {"type": "bool", "default": False}}
    owner = Owner("probe", "probe", in_project.root / "probe", {})
    gate = runner.Gate("probe/seen", {"run": "seen.py", "params": params}, owner, {"depth": 2})
    monkeypatch.setattr(runner, "find", lambda config, name: gate)
    context = {"report": {"done": True}, "params": {"skill": True}, "files": ["other.py"]}
    [result] = runner.run(current.valid(), ["probe/seen"], files=["a.py"], context=context)
    assert result["cause"] == repr([("files", ["a.py"]), ("gate", "probe/seen"), ("params", {"depth": 2, "skill": True}),
                                    ("report", {"done": True})])


def test_changes_are_counted_from_the_base_that_is_named(in_project):
    checks(in_project)
    in_project.write("a.py", "x = 1\n")
    in_project.commit("parent")
    in_project.git("checkout", "-q", "-b", "child")
    in_project.write("b.md", "# b\n")
    assert [r["gate"] for r in gates.run()] == ["project/py", "project/md"]
    assert [r["gate"] for r in gates.run(base="task")] == ["project/md"]


def test_command_from_settings_runs_in_the_directory_the_gate_names(in_project):
    in_project.config({"board": {"use": "paper", "dir": "lists"}, "checks": {"board.paper/lines": {}}})
    in_project.write("lists/list.txt", "one\n")
    [result] = gates.run()
    assert [finding["message"]["text"] for finding in result["findings"]] == ["one"]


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
