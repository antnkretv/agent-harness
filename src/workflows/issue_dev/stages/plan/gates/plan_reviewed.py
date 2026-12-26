"""Gate issue-dev.plan/plan-reviewed: the report has a plan and an answer of every reviewer."""

from collections.abc import Iterator

from core.api import GateResult
from engine.api import journal
from engine.api.types import StepGateInput

from ....gates.result import result
from ....messages import msg


def gate(input: StepGateInput) -> GateResult:
    return result(input["gate"], _problems(input))


# Проверяющих шага меняет проект, поэтому их называет вход шага. В форме отчета методологии ответов проверяющих нет.
def _problems(input: StepGateInput) -> Iterator[str]:
    given = input["report"]["data"]
    if not given.get("plan", "-").strip():   # с записью в checks гейт идет и на шагах без плана
        yield msg("plan_empty")
    if "review" not in given:
        return
    [*_, started] = journal.read(types=["engine/step.started"], step=input["step"])
    for prompt in started["data"]["input"].get("reviewers") or []:
        name = prompt.rpartition("/")[2]
        if not given["review"].get(name, "").strip():
            yield msg("reviewer_silent", name)
