"""Gate issue-dev.fix/findings-resolved: every finding of the review is fixed or rejected with a reason."""

from collections.abc import Collection, Iterator, Mapping
from typing import Any

from core.api import GateResult
from engine.api import data
from engine.api.types import StepGateInput

from ....gates.result import result
from ....messages import msg


def gate(input: StepGateInput) -> GateResult:
    return result(input["gate"], _problems(input))


# Своего id у находки нет, ее называет номер во входе findings.
def _problems(input: StepGateInput) -> Iterator[str]:
    answers = {item.get("id"): item for item in input["report"]["data"]["findings"]}
    for number, finding in enumerate(data.read("findings") or [], 1):
        answer, text = answers.get(str(number), {}), finding["message"]["text"]
        if not _closed(answer, input["files"]):
            yield msg("finding_open", number, text)
        elif "thread" in finding and (answer.get("thread") != finding["thread"] or not answer.get("body", "").strip()):
            yield msg("thread_open", number, finding["thread"])


def _closed(answer: Mapping[str, Any], files: Collection[str]) -> bool:
    """Tells whether an answer has a reason to reject its finding or a trace of the fix."""
    if answer.get("resolution") == "rejected":
        return bool(answer.get("reason", "").strip())
    changed = [item["path"] for item in answer.get("evidence", []) if item["kind"] == "file"]
    return answer.get("resolution") == "fixed" and bool(changed) and all(path in files for path in changed)
