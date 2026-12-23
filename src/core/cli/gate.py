"""ah gate: runs enabled gates, or one gate."""

from ..config import current
from ..gates import gates
from ..refusal import NOT_CLEAN, UNAVAILABLE
from .console.output import hide, result_lines
from .console.usage import Invocation


def run(invocation: Invocation) -> int:
    name = invocation.text("id")
    results = hide(gates.run(current.valid(), [name] if name else None))
    for result in results:
        for line in result_lines(result):
            print(line)
    statuses = {result["status"] for result in results}
    return UNAVAILABLE if "error" in statuses else NOT_CLEAN if "failure" in statuses else 0
