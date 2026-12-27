"""Requests to the dispatcher of a host over SSH."""

import base64
import json
import tempfile
from collections.abc import Iterator, Mapping
from contextlib import contextmanager, suppress
from pathlib import Path

from core.api import config, process, secrets
from core.api.types import ApiError
from modules.environments.types import ExecOut

from ..messages import msg

_SECONDS = 60   # больше срока диспетчера: о своем он говорит сам
_TAIL = 2000


def ask(name: str, tool: str, args: Mapping[str, str]) -> ExecOut:
    """Returns the answer of the host of an environment."""
    at = config.get("environments")[name]
    # На хосте без принудительной команды просьбу получит оболочка: в base64 ей нечего раскрыть.
    request = base64.b64encode(json.dumps({"tool": tool, "args": args}).encode()).decode()
    with _identity() as identity:
        done = process.run(["ssh", "-T", "-F", "none", "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=yes",
                            "-o", "ConnectTimeout=10", *identity, "-p", str(at["port"]), "-l", at["user"],
                            "--", at["host"], "diagnostics", request], timeout=_SECONDS)
    if done["timedOut"]:
        raise ApiError(msg("host_late", name, _SECONDS))
    # Рядом с ответом в выводе бывают предупреждения ssh и sudo.
    for line in reversed(done["output"].splitlines()):
        if line.startswith('{"output": '):
            with suppress(ValueError):   # связь оборвалась посреди ответа
                answer: ExecOut = json.loads(line)
                return answer
    raise ApiError(msg("host_unavailable", name, done["exitCode"], secrets.mask(done["output"]).strip()[-_TAIL:]))


# Ключ не задан - ssh берет ключи пользователя и агента ssh.
@contextmanager
def _identity() -> Iterator[list[str]]:
    """Gives ssh the key of the settings as a file for the time of a request."""
    key = config.settings("environments.linux").get("key")
    if not key:
        yield []
        return
    with tempfile.TemporaryDirectory() as directory:
        file = Path(directory, "key")
        file.touch(mode=0o600)
        file.write_text(key.strip() + "\n", encoding="utf-8")   # без перевода строки в конце ssh ключ не читает
        yield ["-o", "IdentitiesOnly=yes", "-i", str(file)]
