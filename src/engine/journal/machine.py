"""State of the machine: which session leads which run, calls that wait for their session and flags of messages."""

import os
import re
import uuid
from pathlib import Path
from typing import Any, Literal, TypedDict

from core.config import machine
from core.storage import FORMAT, Storage, open_storage

from ..api.types import InputsSource

CORRELATION = "Correlation ID: "
ATTEMPT_ENV = "AH_ATTEMPT"
"""Variable that names the task to the CLI of the agent and its hooks."""

Command = Literal["run", "resume", "skip", "cancel"]

# Сообщение со скиллом внутри JSON: слово перед ah- у каждого агента свое.
_SKILL = re.compile(r'"(?:\s|\\[nrt])*[^\w\s"]*ah-[a-z0-9]')

_SESSIONS, _CALLS, _FLAGS, _SKILLS = "sessions", "calls", "flags", "skills"


class Waiting(TypedDict):
    """Call from a shell whose session the hook has not told yet."""

    id: str          # под ключом запуска лежит последний вызов: забирают только тот, который прочли
    command: Command
    began: bool      # вызов начал запуск


class Message(TypedDict):
    """Flags of the last message with the skill of a workflow."""

    id: str                      # пока запуск начинается, может прийти следующее сообщение
    flags: dict[str, Any]
    stage: str | None
    skip: list[str] | None
    source: InputsSource


# Хук зовут на каждое действие агента, поэтому чужой вызов отсеивается до чтения конфига.
def concerns(text: str) -> bool:
    """Tells whether the input of a hook can be about a run."""
    if ATTEMPT_ENV in os.environ or CORRELATION in text or "ah workflow " in text or _SKILL.search(text):
        return True
    if not _directory().is_dir():
        return False
    with _opened().reading() as group:
        return any(session in text for session in group.values(_SESSIONS))


def leads(session: str) -> str | None:
    """Returns the last run a session was bound to."""
    found: str | None = _value(_SESSIONS, session)
    return found


def bind(session: str, run: str) -> None:
    """Gives a run to a session."""
    with _opened().writing() as group:
        group.put(_SESSIONS, session, run)


def release(session: str) -> None:
    """Forgets a session whose run has ended."""
    with _opened().writing() as group:
        group.remove(_SESSIONS, session)


def call(run: str, command: Command, began: bool = False) -> None:
    """Remembers a call from a shell until the hook tells its session."""
    with _opened().writing() as group:
        group.put(_CALLS, run, Waiting(id=str(uuid.uuid4()), command=command, began=began))


# Первый вывод с id запуска - вызов, следующие только показывают его снова.
def waiting(run: str) -> Waiting | None:
    """Returns the call that waits for its session."""
    found: Waiting | None = _value(_CALLS, run)
    return found


# Одной группой: хук могут позвать дважды сразу или оборвать.
def take(run: str, call: Waiting, session: str | None = None) -> bool:
    """Takes a call unless another process has done it or a newer one has come, and gives the run to a session."""
    with _opened().writing() as group:
        found: Waiting | None = group.value(_CALLS, run)
        if found is None or found["id"] != call["id"]:
            return False
        group.remove(_CALLS, run)
        if session is not None:
            group.put(_SESSIONS, session, run)
            group.remove(_SKILLS, session)
    return True


def tell(session: str, workdir: str, workflow: str, message: Message) -> None:
    """Remembers a message with the skill of a workflow instead of the former one."""
    with _opened().writing() as group:
        group.put(_FLAGS, f"{workdir}|{workflow}", message)
        group.put(_SKILLS, session, workflow)


def told(workdir: str, workflow: str) -> Message | None:
    """Returns the flags the next run of a workflow in a working copy gets."""
    found: Message | None = _value(_FLAGS, f"{workdir}|{workflow}")
    return found


def spend(workdir: str, workflow: str, message: Message) -> None:
    """Forgets the flags a run has taken unless a newer message has come."""
    key = f"{workdir}|{workflow}"
    with _opened().writing() as group:
        found: Message | None = group.value(_FLAGS, key)
        if found is not None and found["id"] == message["id"]:
            group.remove(_FLAGS, key)


def asked(session: str) -> str | None:
    """Returns the workflow whose skill the last message to a session has named."""
    found: str | None = _value(_SKILLS, session)
    return found


def _directory() -> Path:
    return machine.state() / f"v{FORMAT}"


def _opened() -> Storage:
    return open_storage(_directory(), lambda data, copy: None)


def _value(space: str, key: str) -> Any:
    if not _directory().is_dir():
        return None
    with _opened().reading() as group:
        return group.value(space, key)
