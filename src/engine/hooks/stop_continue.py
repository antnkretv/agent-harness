"""Keeps a session on the task it has not reported."""

from ..api.types import HookIn, HookOut, RunView
from ..journal.log import Draft
from ..messages import msg
from ..run.accept import blocked
from ..run.here import alone


# Процесс расширения сам спрашивает человека, его сессию не держат. Отчет, который уже принимают, сдавать снова не велят.
def rule(event: HookIn, run: RunView | None) -> HookOut | None:
    if run is None or run["state"] != "waiting" or "attempt" not in run or run.get("procedure"):
        return None
    with alone() as here:
        step = here.run.step if here else None
        if here is None or step is None or step.attempt != run["attempt"] or here.run.status != "waiting":
            return None
        count, limit = here.run.continues + 1, here.scope.engine_limit("stopContinues")
        if count > limit:
            here.emit(blocked(run["run"], "stopContinues", msg("stop_limit", limit), run["stage"], run["step"]))
            return {"decision": "allow"}
        here.emit(Draft("engine/hook.continued", {"count": count}, run["stage"], run["step"]))
        return {"decision": "continue", "message": here.journal.text(step.text) or run["attempt"]}
