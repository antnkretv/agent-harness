"""Keeps a session on the task it has not reported."""

from ..api.types import HookIn, HookOut, RunView
from ..journal.log import Draft
from ..run.here import alone


# Агент мог закончить ход вопросом человеку, а узнать вопрос нечем: хук напоминает о задании и отпускает, запуск ждет дальше.
# Процесс расширения сам спрашивает человека, его сессию не держат. Отчет, который уже принимают, сдавать снова не велят.
def rule(event: HookIn, run: RunView | None) -> HookOut | None:
    if run is None or run["state"] != "waiting" or "attempt" not in run or run.get("procedure"):
        return None
    with alone() as here:
        step = here.run.step if here else None
        if here is None or step is None or step.attempt != run["attempt"] or here.run.status != "waiting":
            return None
        count = here.run.continues + 1
        # Субагенты работают в фоне: сессия проснется с их итогом и остановится еще раз.
        if here.run.working or count > here.scope.engine_limit("stopContinues"):
            return {"decision": "allow"}
        here.emit(Draft("engine/hook.continued", {"count": count}, run["stage"], run["step"]))
        return {"decision": "continue", "message": here.journal.text(step.text) or run["attempt"]}
