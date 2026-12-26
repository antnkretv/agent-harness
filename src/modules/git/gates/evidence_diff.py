"""Gate git/evidence-diff: files of the evidence are in the diff of the step and the diff stays in its scope."""

from collections.abc import Iterator

from core.api import Finding, GateResult, context
from engine.api.types import StepGateInput

from ..messages import msg
from .result import finding, result


def gate(input: StepGateInput) -> GateResult:
    return result(input["gate"], _findings(input))


def _findings(input: StepGateInput) -> Iterator[Finding]:
    # ah gate зовет гейт без отчета.
    evidence = [item for requirement in (input.get("report", {}).get("requirements") or []) for item in requirement["evidence"]]
    for path in sorted({item["path"] for item in evidence if item["kind"] == "file"} - {*input["files"]}):
        yield finding(input["gate"], msg("evidence_not_changed", path), path)
    if masks := input["params"].get("scope"):
        inside = {*context.matching(input["files"], masks)}
        for path in input["files"]:
            if path not in inside:
                yield finding(input["gate"], msg("scope_left", path), path)
