"""Gate agents/evidence-commands: the last runs of the commands of the evidence on the step have its exit codes."""

from collections.abc import Iterator

from core.api import Finding, GateResult, secrets
from engine.api.types import StepGateInput

from ..messages import msg
from ..trace import shell, transcript
from ..trace.step import visit
from .result import finding, result


def gate(input: StepGateInput) -> GateResult:
    return result(input["gate"], _findings(input))


def _findings(input: StepGateInput) -> Iterator[Finding]:
    # ah gate зовет гейт без отчета.
    evidence = [item for requirement in (input.get("report", {}).get("requirements") or []) for item in requirement["evidence"]]
    claimed = [(item["command"], item["exitCode"]) for item in evidence if item["kind"] == "command"]
    if not claimed:
        return
    events = visit(input["step"])
    ran = shell.recorded(events)
    if input.get("source") == "transcript":
        told = transcript.told(events)
        if told is None:   # сверить нечем
            return
        ran = shell.called(told["calls"])
    last = {_plain(command): code for command, code in ran}
    for command, code in dict.fromkeys(claimed):
        if _plain(command) not in last:
            yield finding(input["gate"], msg("command_unseen", command))
            continue
        ended = last[_plain(command)]
        if ended is None:
            yield finding(input["gate"], msg("command_code_unknown", command))
        elif ended != code:
            yield finding(input["gate"], msg("command_code_differs", ended, code, command))


def _plain(command: str) -> str:
    """Returns a command the way the journal keeps it, without extra spaces."""
    return " ".join(secrets.mask(command).split())
