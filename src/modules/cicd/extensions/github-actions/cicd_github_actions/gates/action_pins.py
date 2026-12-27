"""Gate action-pins: actions of others are pinned to a commit hash."""

import re
from collections.abc import Iterator

from core.api import Finding, GateResult
from core.api.types import GateInput

from ..messages import msg
from .found import changed, finding, result

_USES = re.compile(r"^\s*(?:-\s+)?(?:\{(?:.*,)?\s*)?uses:\s*[\"']?([^\s\"'#,}]+)")
_PINNED = re.compile(r"\./.*|docker://.+@sha256:[0-9a-f]{64}|(?!docker:).+@[0-9a-f]{40}")


def gate(input: GateInput) -> GateResult:
    return result(input["gate"], _loose(input))


def _loose(input: GateInput) -> Iterator[Finding]:
    for file, text in changed(input["files"]).items():
        for number, line in enumerate(text.splitlines(), 1):
            if (used := _USES.match(line)) and not _PINNED.fullmatch(used[1]):
                yield finding(input["gate"], msg("github_pin", used[1]), file, number)
