"""Gate issue-dev.ready/accepted-advice: files of the accepted advice have changed since the review."""

from collections.abc import Iterator

from core.api import GateResult, context
from engine.api import journal
from engine.api.types import StepGateInput

from ....gates.result import result
from ....messages import msg


def gate(input: StepGateInput) -> GateResult:
    return result(input["gate"], _problems(input))


# Совет мог закрыть и прошлый заход на этап, поэтому дифф - от первого задания в запуске.
def _problems(input: StepGateInput) -> Iterator[str]:
    advice = input["report"]["data"]["advice"]
    if not advice:
        return
    first = next(journal.read(types=["engine/agent.task.assigned"], step=input["step"]))
    changed = context.diff(first["data"]["head"])
    for item in advice:
        files = item.get("files", [])
        if not files or not {*files} <= {*changed}:
            yield msg("advice_open", item.get("advice", ""), ", ".join(path for path in files if path not in changed) or "files")
