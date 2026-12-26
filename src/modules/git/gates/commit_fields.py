"""Gate git/commit-fields: texts of commits and of the PR in a report keep to the templates and the limits."""

from collections.abc import Iterator

from core.api import Finding, GateResult
from engine.api.types import StepGateInput

from ..messages import msg
from ..repo import local, merging, message, texts
from .result import finding, result


def gate(input: StepGateInput) -> GateResult:
    return result(input["gate"], (finding(input["gate"], msg("field_wrong", field, problem)) for field, problem in _problems(input)))


def _problems(input: StepGateInput) -> Iterator[tuple[str, str]]:
    """Returns the fields of a report with what is wrong in them."""
    if "report" not in input:   # ah gate зовет гейт без отчета
        return
    report, issue = input["report"], input["params"].get("issue") or ""
    data = report.get("data", {})
    if merging.begun() or local.edited():
        yield from (("commit", problem) for problem in message.wrong(report.get("commit", {}), issue))
    if "squash" in data:
        yield from (("squash", problem) for problem in message.wrong(data["squash"], issue))
    # Пустой message - без правки текста PR; вместе со squash отчет сдает текст всего изменения, и заголовок нужен.
    text = data.get("message", {})
    if "title" in text:
        yield from (("message.title", problem) for problem in message.problems(text["title"], ""))
        if "slots" not in text:
            yield "message", msg("field_absent", "slots")
        else:
            yield from (("message.slots", problem) for problem in texts.wrong(text["slots"]))
    elif "squash" in data and "message" in data:
        yield "message", msg("field_absent", "title")
