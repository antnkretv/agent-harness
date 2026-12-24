"""Runs a journal command asks for with the ones of the same tasks on other machines."""

from collections.abc import Sequence

from core.config.effective import Config
from core.lib.mask import mask
from core.registry import calls

from ..api.types import RemoteState
from ..run.state import Run
from .log import Warn, of_project
from .records import Recorded, chosen


def everywhere(config: Config, run: str | None, take: int, warn: Warn) -> list[Recorded]:
    """Returns the runs a command asks for, each with the runs of its task outside this machine."""
    own = chosen(config.project, [], run=run, take=take, warn=warn)
    return chosen(config.project, _of_tasks(config, own, warn), run=run, take=take, warn=warn)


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
