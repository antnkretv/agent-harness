"""ah observability serve: serves telemetry to the agent over stdio."""

import json
import sys
from collections.abc import Mapping
from typing import Any

from core.api import ActionResult, cli

from ..servers import telemetry


def run(command: cli.Command) -> int:
    cli.parse(command)
    for line in sys.stdin:
        reply = telemetry.reply(json.loads(line), _alerts)
        if reply is not None:
            cli.write(reply)
            sys.stdout.flush()
    return 0


def _alerts(input: Mapping[str, Any]) -> ActionResult[Any]:
    try:
        return cli.invoke("alerts", input)
    except cli.Refusal as refusal:
        return {"status": "error", "cause": str(refusal)}
