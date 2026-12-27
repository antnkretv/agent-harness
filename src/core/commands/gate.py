"""ah gate: runs enabled gates, or one gate."""

from ..cli.output import findings_code, hide, result_lines, warn
from ..cli.usage import Invocation
from ..config import current
from ..gates import gates
from ..lib.refusal import UNAVAILABLE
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
    if any(result["status"] == "error" for result in results):
        return UNAVAILABLE
    return findings_code([finding for result in results if result["status"] == "failure" for finding in result["findings"]])
