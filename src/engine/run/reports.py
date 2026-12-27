"""Reports as the command takes them."""

import json
from collections.abc import Mapping
from typing import Any

from core.lib.refusal import INVALID, NOT_CLEAN, Refusal

from ..context.form import contract, report_problem
from ..journal.log import json_value
from ..messages import msg
from .accept import receive
from .gates import abilities, agent_of
from .live import Live
from .service import Service, renew

_SUBAGENT = "subagent.start"


def received(service: Service, attempt: str, text: str) -> Live:
    """Takes the report of an attempt and goes on with its run."""
    run = service.of_attempt(attempt)

    def take(live: Live) -> None:
        renew(live, "report")
        step = live.run.step
        if step is None or step.attempt != attempt or live.run.blocked:
            raise Refusal(NOT_CLEAN, msg("attempt_stale", attempt))
        report = _read(live, attempt, text)
        agent = agent_of(live.config, live.run.agent)
        if step.mode == "subagent" and agent and _SUBAGENT in abilities(agent)["hooks"]["events"] \
                and attempt not in live.run.delegated:
            raise Refusal(NOT_CLEAN, msg("subagent_none", attempt))
        # CLI агента сдает отчет изнутри чужого вызова: дальше запуск ведет тот вызов.
        live.only = step.mode == "headless"
        receive(live, report)

    return service.lead(run, take)


def _read(live: Live, attempt: str, text: str) -> dict[str, Any]:
    """Reads a report by its form."""
    try:
        report = json_value(json.loads(text))
    except ValueError as error:
        raise Refusal(INVALID, msg("report_not_json", error)) from None
    step = live.run.step
    assert step
    wrong = report_problem(live.config, report, contract(live.config, step.input["prompt"]))
    if wrong:
        raise Refusal(INVALID, msg("report_wrong", wrong))
    if wrong := _steps_problem(live, report):
        raise Refusal(INVALID, msg("report_wrong", wrong))
    if report["attempt"] != attempt:
        raise Refusal(INVALID, msg("report_wrong", msg("report_attempt", report["attempt"], attempt)))
    found: dict[str, Any] = report
    return found


# Требование с областью видят только шаги из нее.
def _steps_problem(live: Live, report: Mapping[str, Any]) -> str | None:
    """Returns the first requirement no agent step would get."""
    scope = live.scope
    known = [f"{place}.{way.item['id']}" for place in scope.ids for way in scope.steps(place) if way.item.get("uses") == "agent"]
    for number, item in enumerate(report.get("data", {}).get("requirements") or []):
        if "steps" in item and (not item["steps"] or not set(item["steps"]) <= set(known)):
            return msg("report_steps", f"data.requirements.{number}.steps", ", ".join(known))
    return None
