"""Вопросы установщика в псевдотерминале: smoke и пробы промптов ставят проект настоящими ah init и ah change.

Вопрос questionary ждет ввода, когда prompt_toolkit включил вставку скобками (PASTE) и дорисовал кадр
(DRAWN): тогда драйвер отвечает клавишами вопроса, по умолчанию - Enter, то есть ответом по умолчанию.
"""

from __future__ import annotations

import os
import re
import select
import signal
import struct
from typing import NamedTuple

PASTE, DRAWN = b"\x1b[?2004h", b"\x1b[?7h"
ESCAPE = re.compile(r"\x1b(?:\[[0-9;?]*[ -/]*[@-~]|[()][0-9A-Za-z]|[=>])")
ENTER = b"\r"
QUESTIONS_MAX = 500
UNUSED = 125


class Dialog(NamedTuple):
    code: int
    output: str
    frames: list[str]

    @property
    def asked(self) -> list[str]:
        return [title(frame) for frame in self.frames]


def visible(raw: bytes) -> str:
    return ESCAPE.sub("", raw.decode("utf-8", "replace")).replace("\r", "")


def title(frame: str) -> str:
    return next((line[2:].strip() for line in frame.splitlines() if line.startswith("? ")), "")


def dialog(command: list[str], cwd, env: dict[str, str], keys: dict | None = None, quiet: int = 120) -> Dialog:
    """keys: начало текста вопроса -> клавиши; значение - байты, функция кадра вопроса или список шагов, где
    каждый следующий шаг идет после перерисовки кадра на предыдущий. Ключ, чей вопрос так и не прозвучал, -
    код UNUSED: иначе разошедшийся текст вопроса молча получил бы Enter. Модули псевдотерминала есть только
    на Linux и macOS, поэтому их грузит вызов, а не импорт: kit.py на Windows работает без smoke."""
    import fcntl
    import pty
    import termios

    pid, fd = pty.fork()
    if pid == 0:
        try:
            # Ширина 1000 колонок держит вопрос одной строкой, а NO_CPR снимает запрос позиции курсора:
            # псевдотерминал на него не отвечает.
            fcntl.ioctl(0, termios.TIOCSWINSZ, struct.pack("HHHH", 500, 1000, 0, 0))
            os.chdir(cwd)
            os.execvpe(command[0], command, {**env, "TERM": "xterm", "PROMPT_TOOLKIT_NO_CPR": "1"})
        finally:
            os._exit(127)
    keys = keys or {}
    raw, mark, steps, frame, frames, used = bytearray(), 0, [], "", [], set()
    while True:
        if len(frames) > QUESTIONS_MAX or not select.select([fd], [], [], quiet)[0]:
            os.kill(pid, signal.SIGKILL)
            raw += f"\n[{len(frames)} вопросов, {quiet} с без вывода: вопрос не принял ответ]\n".encode()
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
                frames.append(frame)
                text = next((text for text in keys if title(frame).startswith(text)), None)
                used.add(text)
                found = keys.get(text, ENTER)
                steps = list(found) if isinstance(found, list) else [found]
            step = steps.pop(0)
            os.write(fd, step(frame) if callable(step) else step)
            mark = len(raw)
    _, status = os.waitpid(pid, 0)
    os.close(fd)
    code = os.waitstatus_to_exitcode(status)
    unused = [text for text in keys if text not in used]
    if unused:
        code, raw = UNUSED, raw + f"\n[вопрос не прозвучал: {'; '.join(unused)}]\n".encode()
    return Dialog(code, visible(bytes(raw)), frames)
