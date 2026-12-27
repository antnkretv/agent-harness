"""Gate issue-dev.ready/accepted-advice: files of the accepted advice have changed since the stage began."""

from collections.abc import Iterator

from core.api import GateResult, context, process
from engine.api import journal
from engine.api.types import StepGateInput

from ....gates.result import result
from ....messages import msg


def gate(input: StepGateInput) -> GateResult:
    return result(input["gate"], _problems(input))


# Совет обычно о файле, который ветка меняла и до ревью, поэтому дифф ветки ничего не доказал бы. Совет мог закрыть и прошлый заход
# на этап: дифф - от первого задания в запуске.
def _problems(input: StepGateInput) -> Iterator[str]:
    advice = input["report"]["data"]["advice"]
    if not advice:
        return
    first = next(journal.read(types=["engine/agent.task.assigned"], step=input["step"]))
    # Вместе с базой в ветку приходят и чужие правки, в диффе ветки их нет ни сейчас, ни в начале этапа.
    head = first["data"]["head"]
    before = process.run(["git", "diff", "--name-only", "--no-renames", "-z", f"{input['base']}...{head}"])["output"].split("\0")
    changed = {*context.diff(head)} & {*input["files"], *before}
    for item in advice:
        files = item.get("files", [])
        left = [path for path in files if path not in changed]
        if left or not files:
            yield msg("advice_open", item.get("advice", ""), ", ".join(left) or "files")
