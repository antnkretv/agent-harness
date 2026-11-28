"""Вопросы установщика в псевдотерминале: smoke и пробы промптов ставят проект настоящими ah init и ah change.

Вопрос questionary ждет ввода, когда prompt_toolkit включил вставку скобками (PASTE) и дорисовал кадр
(DRAWN): тогда драйвер отвечает клавишами вопроса, по умолчанию - Enter, то есть ответом по умолчанию.
"""

from __future__ import annotations

import fcntl
import os
import pty
import re
import select
import signal
import struct
import termios
from typing import NamedTuple

PASTE, DRAWN = b"\x1b[?2004h", b"\x1b[?7h"
ESCAPE = re.compile(r"\x1b(?:\[[0-9;?]*[ -/]*[@-~]|[()][0-9A-Za-z]|[=>])")
ENTER = b"\r"
QUESTIONS_MAX = 500


class Dialog(NamedTuple):
    code: int
    output: str
    asked: list[str]
    frames: list[str]


def visible(raw: bytes) -> str:
    return ESCAPE.sub("", raw.decode("utf-8", "replace")).replace("\r", "")


def title(frame: str) -> str:
    return next((line[2:].strip() for line in frame.splitlines() if line.startswith("? ")), "")


def dialog(command: list[str], cwd, env: dict[str, str], keys: dict | None = None, quiet: int = 300) -> Dialog:
    """keys: начало текста вопроса -> клавиши; значение - байты, функция кадра вопроса или список шагов, где
    каждый следующий шаг идет после перерисовки кадра на предыдущий."""
    pid, fd = pty.fork()
    if pid == 0:
        try:
            fcntl.ioctl(0, termios.TIOCSWINSZ, struct.pack("HHHH", 500, 1000, 0, 0))
            os.chdir(cwd)
            os.execvpe(command[0], command, {**env, "TERM": "xterm", "PROMPT_TOOLKIT_NO_CPR": "1"})
        finally:
            os._exit(127)
    raw, mark, steps, frame, asked, frames = b"", 0, [], "", [], []
    while True:
        if len(asked) > QUESTIONS_MAX or not select.select([fd], [], [], quiet)[0]:
            os.kill(pid, signal.SIGKILL)
            raw += f"\n[{len(asked)} вопросов, {quiet} с без вывода: вопрос не принял ответ]\n".encode()
            break
        try:
            chunk = os.read(fd, 65536)
        except OSError:
            chunk = b""
        if not chunk:
            break
        raw += chunk
        while True:
            start = mark if steps else raw.find(PASTE, mark)
            end = raw.find(DRAWN, start) if start >= 0 else -1
            if end < 0:
                break
            if not steps:
                frame = visible(raw[start:end])
                asked.append(title(frame))
                frames.append(frame)
                found = next((value for text, value in (keys or {}).items() if asked[-1].startswith(text)), ENTER)
                steps = list(found) if isinstance(found, list) else [found]
            step = steps.pop(0)
            os.write(fd, step(frame) if callable(step) else step)
            mark = len(raw)
    _, status = os.waitpid(pid, 0)
    os.close(fd)
    code = os.waitstatus_to_exitcode(status)
    return Dialog(code, visible(raw), asked, frames)
