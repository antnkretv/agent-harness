"""Gate issue-dev/requirements-reported: open requirements of the step have a status and evidence."""

from collections.abc import Iterator

from core.api import GateResult
from engine.api import context
from engine.api.types import StepGateInput

from ..messages import msg
from .requirements import told
from .result import result


def gate(input: StepGateInput) -> GateResult:
    return result(input["gate"], _problems(input))


# Список - каким его видел агент: номера требований из added он еще не знает, а у закрытых свидетельство уже принято.
def _problems(input: StepGateInput) -> Iterator[str]:
    given = told(input["report"])
    for item in context.current()["requirements"]:
        if item["status"] != "open":
            continue
        if item["id"] not in given:
            yield msg("requirement_not_told", item["id"], item["text"])
        elif given[item["id"]]["status"] != "none" and not given[item["id"]]["evidence"]:
            yield msg("requirement_no_evidence", item["id"], item["text"])
