"""ah tools mcp serve: proxies a server over stdio."""

import sys

from core.api import cli

from ...servers.proxy import Proxy


# Свои объекты над дескрипторами: Python при выходе не сможет закрыть sys.stdin, который еще читает поток прокси.
def run(command: cli.Command) -> int:
    with open(sys.stdout.fileno(), "wb", closefd=False) as answers:
        Proxy(cli.parse(command)["name"], open(sys.stdin.fileno(), "rb", closefd=False), answers).run()
    return 0
