"""ah observability serve: serves telemetry to the agent over stdio."""

import json
import sys
from io import TextIOWrapper

from core.api import cli

from ..servers import telemetry


def run(command: cli.Command) -> int:
    cli.parse(command)
    for stream in (sys.stdin, sys.stdout):
        if isinstance(stream, TextIOWrapper):
            stream.reconfigure(encoding="utf-8")  # MCP передает UTF-8 при любой кодировке системы
    for line in sys.stdin:
        reply = telemetry.reply(json.loads(line))
        if reply is not None:
            cli.write(reply)
            sys.stdout.flush()
    return 0
