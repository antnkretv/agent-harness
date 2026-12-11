from __future__ import annotations
import os
import signal
import subprocess
from pathlib import Path
from ci_common import msg
from agent_models import Session, SessionError, Stopped

GRACE_SECONDS = 10


def kill(process: subprocess.Popen, signum: int) -> None:
    try:
        os.killpg(process.pid, signum)
    except ProcessLookupError:
        pass
    except AttributeError:
        process.kill()


def stop(process: subprocess.Popen) -> None:
    kill(process, signal.SIGTERM)
    try:
        process.wait(timeout=GRACE_SECONDS)
    except subprocess.TimeoutExpired:
        pass
    kill(process, getattr(signal, "SIGKILL", signal.SIGTERM))
    process.wait()


def execute(session: Session, command: list[str], log: Path) -> int:
    minutes = session.args.timeout_minutes
    with log.open("w", encoding="utf-8") as output:
        process = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=output, env=session.env,
                                   cwd=session.workdir, text=True, encoding="utf-8", errors="replace", start_new_session=True)
        try:
            process.communicate(input=session.prompt, timeout=minutes * 60 if minutes else None)
        except subprocess.TimeoutExpired:
            stop(process)
            raise SessionError(msg("agent_run_timeout", session.args.provider, format(minutes, "g"))) from None
        except Stopped:
            stop(process)
            raise
        kill(process, getattr(signal, "SIGKILL", signal.SIGTERM))
    return process.returncode


def on_signal(signum: int, _frame: object) -> None:
    for name in ("SIGINT", "SIGTERM"):
        signal.signal(getattr(signal, name), signal.SIG_IGN)
    raise Stopped(signum)
