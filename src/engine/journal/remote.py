"""State directories of runs on other machines."""

from collections.abc import Callable, Sequence

from core.config.effective import Config
from core.registry import calls

from ..api.types import RemoteState
from .log import of_project
from .records import Recorded


# Чужие запуски - дополнение к своим: их отказ команду не останавливает.
def of_tasks(config: Config, runs: Sequence[Recorded], warn: Callable[[str], None]) -> list[RemoteState]:
    """Asks modules for the runs of the same tasks outside this machine."""
    from ..run.state import Run

    owners = calls.implementers(config, "logs")
    if not owners:
        return []
    asked: list[dict[str, str | int]] = []
    for recorded in runs:
        run = Run(recorded.run)
        run.apply(of_project(config).records(recorded.run))
        given: dict[str, str | int] = {name: value for name, value in (("change", run.change), ("branch", run.branch)) if value}
        if given not in asked:
            asked.append(given)
    found: list[RemoteState] = []
    for owner in owners.values():
        for item in asked:
            result = calls.invoke(config, owner, "logs", item)
            if result["status"] != "success":
                warn(str(result.get("cause", f"{owner.id}: {result['status']}")))
                break
            found += result["data"]["states"]
    return found
