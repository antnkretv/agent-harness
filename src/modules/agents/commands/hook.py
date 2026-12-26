"""ah agents hook: handles an agent hook."""

import json
import sys

from core.api import cli
from engine.api import hooks


# Любой сбой - код 0 и пустой вывод: хук не мешает агенту работать.
def run(command: cli.Command) -> int:
    given = cli.parse(command)
    text = sys.stdin.buffer.read().decode("utf-8", "replace")
    if not hooks.concerns(text):
        return 0
    answer = hooks.answer(given["agent"], given["event"], json.loads(text))
    if answer is None:
        return 0
    print(answer[0])
    return answer[1]
