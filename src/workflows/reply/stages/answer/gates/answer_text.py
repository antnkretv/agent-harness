"""Gate reply.answer/answer-text: the answer has a text and evidence and changes no files."""

from collections.abc import Iterator
from pathlib import Path

from core.api import Finding, GateResult
from engine.api import context
from engine.api.types import StepGateInput

from ....messages import msg


def gate(input: StepGateInput) -> GateResult:
    name = input["gate"]
    found: list[Finding] = [{"ruleId": name, "message": {"text": text}} for text in _problems(input)]
    return {"gate": name, "status": "failure", "findings": found} if found else {"gate": name, "status": "success"}


def _problems(input: StepGateInput) -> Iterator[str]:
    given, workdir = input["report"]["data"], Path(context.current()["workdir"])
    if not given["answer"].strip():
        yield msg("answer_empty")
    if not given["evidence"]:
        yield msg("answer_no_evidence")
    for item in given["evidence"]:
        if item["kind"] in ("file", "read") and not (workdir / item["path"]).is_file():
            yield msg("evidence_no_file", item["path"])
    yield from (msg("file_changed", path) for path in input["files"])
