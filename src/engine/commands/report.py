"""ah workflow report: accepts an agent report and advances the workflow."""

import sys
from pathlib import Path

from core.cli.output import warn
from core.cli.usage import Invocation
from core.config import current
from core.lib.refusal import INVALID, Refusal

from ..cli.answer import show
from ..run import answer
from ..run.reports import received
from ..run.service import Service


def run(invocation: Invocation) -> int:
    service = Service(current.valid(), warn)
    attempt, file = invocation.text("attempt") or "", invocation.text("file")
    try:
        text = Path(file).read_text(encoding="utf-8") if file else sys.stdin.buffer.read().decode("utf-8")
    except (OSError, ValueError) as error:
        raise Refusal(INVALID, f"{file or 'stdin'}: {error}") from None
    return show(answer.of(received(service, attempt, text)))
