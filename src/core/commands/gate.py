"""ah gate: runs enabled gates, or one gate."""

from ..cli.output import hide, result_lines, warn
from ..cli.usage import Invocation
from ..config import current
from ..gates import gates
from ..lib.refusal import NOT_CLEAN, UNAVAILABLE
from ..messages import msg


def run(invocation: Invocation) -> int:
    name = invocation.text("id")
    config = current.valid()
    if name and config.checks().get(name) == "off":
        warn(msg("gate_off", name))
    results = hide(gates.run(config, [name] if name else None))
    for result in results:
        for line in result_lines(result):
            print(line)
    statuses = {result["status"] for result in results}
    return UNAVAILABLE if "error" in statuses else NOT_CLEAN if "failure" in statuses else 0
