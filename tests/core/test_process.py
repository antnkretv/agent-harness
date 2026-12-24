"""core.api.process: commands in their own process group, the whole output, timeouts."""

import os
import sys
import time

from core.api import process


def py(code):
    return [sys.executable, "-c", code]


def test_run_returns_exit_code_and_output(in_project):
    result = process.run(py("import sys; print('hello'); sys.exit(4)"))
    assert result["exitCode"] == 4
    assert result["timedOut"] is False
    assert "hello" in result["output"]


def test_stderr_is_captured(in_project):
    assert "oops" in process.run(py("import sys; sys.stderr.write('oops')"))["output"]


def test_long_output_is_returned_whole(in_project):
    assert process.run(py("print('y' * 300000)"))["output"].strip() == "y" * 300000


def test_string_command_and_cwd_and_env(in_project, tmp_path):
    result = process.run(f"{sys.executable} -c \"import os; print(os.getcwd(), os.environ['T_VALUE'])\"",
                         cwd=str(tmp_path), env={**os.environ, "T_VALUE": "42"})
    assert str(tmp_path) in result["output"] and "42" in result["output"]


def test_missing_program_is_127(in_project):
    assert process.run(["no-such-program-xyz"])["exitCode"] == 127


def test_timeout_ends_whole_process_group(in_project, tmp_path):
    marker = tmp_path / "child-alive"
    child = f"import time, pathlib; time.sleep(2); pathlib.Path({str(marker)!r}).write_text('x')"
    parent = f"import subprocess, sys, time; subprocess.Popen([sys.executable, '-c', {child!r}]); time.sleep(30)"
    started = time.monotonic()
    result = process.run(py(parent), timeout=1)
    assert result["timedOut"] is True
    assert time.monotonic() - started < 10
    time.sleep(3)
    assert not marker.exists()


def test_nothing_is_printed_to_console(in_project, capfd):
    process.run(py("print('quiet please')"))
    out, err = capfd.readouterr()
    assert "quiet please" not in out + err
