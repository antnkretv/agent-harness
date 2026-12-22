"""core.api.process: commands in their own process group, output by reference, timeouts."""

import os
import sys
import time

from core.api import journal, process


def py(code):
    return [sys.executable, "-c", code]


def test_run_returns_exit_code_and_output_tail(flow, in_project):
    flow.start()
    result = process.run(py("import sys; print('hello'); sys.exit(4)"))
    assert result["exitCode"] == 4
    assert result["timedOut"] is False
    assert "hello" in result["output"]["tail"]


def test_full_output_is_kept_in_journal(flow, in_project):
    flow.start()
    result = process.run(py("print('y' * 300000)"))
    assert len(result["output"]["tail"]) < 300000
    assert journal.text(result["output"]).strip() == "y" * 300000


def test_stderr_is_captured(flow, in_project):
    flow.start()
    assert "oops" in process.run(py("import sys; sys.stderr.write('oops')"))["output"]["tail"]


def test_string_command_and_cwd_and_env(flow, in_project, tmp_path):
    flow.start()
    result = process.run(f"{sys.executable} -c \"import os; print(os.getcwd(), os.environ['T_VALUE'])\"",
                         cwd=str(tmp_path), env={**os.environ, "T_VALUE": "42"})
    assert str(tmp_path) in result["output"]["tail"] and "42" in result["output"]["tail"]


def test_missing_program_is_127(flow, in_project):
    flow.start()
    assert process.run(["no-such-program-xyz"])["exitCode"] == 127


def test_timeout_ends_whole_process_group(flow, in_project, tmp_path):
    flow.start()
    marker = tmp_path / "child-alive"
    child = f"import time, pathlib; time.sleep(2); pathlib.Path({str(marker)!r}).write_text('x')"
    parent = f"import subprocess, sys, time; subprocess.Popen([sys.executable, '-c', {child!r}]); time.sleep(30)"
    started = time.monotonic()
    result = process.run(py(parent), timeout=1)
    assert result["timedOut"] is True
    assert time.monotonic() - started < 10
    time.sleep(3)
    assert not marker.exists()


def test_nothing_is_printed_to_console(flow, in_project, capfd):
    flow.start()
    process.run(py("print('quiet please')"))
    out, err = capfd.readouterr()
    assert "quiet please" not in out + err
