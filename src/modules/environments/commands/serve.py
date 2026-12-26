"""ah environments serve: serves an environment to the agent over stdio."""

import sys
from io import TextIOWrapper
from typing import cast

from core.api import cli

from ..servers.stand import Server


def run(command: cli.Command) -> int:
    # MCP идет в UTF-8, а кодировку потоков Python берет из локали. Негодный байт сервер не останавливает.
    for stream in (sys.stdin, sys.stdout):
        cast(TextIOWrapper, stream).reconfigure(encoding="utf-8", errors="replace")
    server = Server(cli.parse(command)["name"])
    for line in sys.stdin:
        reply = server.reply(line)
        if reply is not None:
            cli.write(reply)
            sys.stdout.flush()
    return 0
