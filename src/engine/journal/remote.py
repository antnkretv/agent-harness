"""Runs a journal command asks for with the ones of the same tasks on other machines."""

import shutil
from collections.abc import Iterator, Sequence
from contextlib import contextmanager

from core.config.effective import Config
from core.lib.mask import mask
from core.registry import calls

from ..api.types import RemoteState
from ..run.state import Run
from .log import Warn, of_project
from .records import Recorded, chosen


# Скачанные каталоги живут, пока их читают.
@contextmanager
def everywhere(config: Config, run: str | None, take: int, warn: Warn) -> Iterator[list[Recorded]]:
    """Gives the runs a command asks for, each with the runs of its task outside this machine."""
    states = _of_tasks(config, chosen(config.project, [], run=run, take=take, warn=warn), warn)
    try:
        yield chosen(config.project, states, run=run, take=take, warn=warn)
    finally:
        for state in states:
            shutil.rmtree(state["path"], ignore_errors=True)


# Чужие запуски - дополнение к своим: их отказ команду не останавливает.
def _of_tasks(config: Config, runs: Sequence[Recorded], warn: Warn) -> list[RemoteState]:
    """Asks modules for the runs of the same tasks outside this machine."""
    owners = calls.implementers(config, "logs")
    if not owners:
        return []
    journal = of_project(config)
    asked: list[dict[str, str | int]] = []
    for recorded in runs:
        run = Run(recorded.run, journal.records(recorded.run))
        given: dict[str, str | int] = {name: value for name, value in (("change", run.change), ("branch", run.branch)) if value}
        if given not in asked:
            asked.append(given)
    found: list[RemoteState] = []
    for owner in owners.values():
        for item in asked:
            result = calls.invoke(config, owner, "logs", item)
            if result["status"] != "success":
                warn(mask(str(result.get("cause", f"{owner.id}: {result['status']}")), config.secret_values()))
                break
            found += result["data"]["states"]
    return found
