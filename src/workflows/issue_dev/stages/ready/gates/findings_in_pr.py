"""Gate issue-dev.ready/findings-in-pr: the PR puts nothing off when its findings are fixed in it."""

import re
from collections.abc import Iterator

from core.api import GateResult, config, context
from engine.api import data
from engine.api.types import StepGateInput

from ....gates.quotes import plain
from ....gates.result import result
from ....messages import msg
from ....types import ChangeText

_CODE = re.compile(r"```.*?```|`[^`]*`|^\s*>.*?$", re.DOTALL | re.MULTILINE)


def gate(input: StepGateInput) -> GateResult:
    return result(input["gate"], _problems(input))


# Об отсрочке, которую решил человек, PR говорит при любой настройке.
def _problems(input: StepGateInput) -> Iterator[str]:
    if config.get("workflows.issue-dev.settings.findings") != "same-pr" or any(item["status"] == "deferred" for item in input["requirements"]):
        return
    message: ChangeText | None = data.read("message")
    texts = [message["title"], *message["slots"].values()] if message else []
    texts += (item.get("answer", "") for item in input["report"]["data"]["threads"])
    # Шаблон, а не код: проект, который пишет PR на другом языке, дает свои слова.
    phrases = [phrase.casefold() for phrase in context.render("issue-dev.ready/deferral", {}).splitlines() if phrase]
    # Те же слова в задаче называют ее предмет.
    task = " ".join((input.get("task", ""), *(item["text"] for item in input["requirements"])))
    phrases = [phrase for phrase in phrases if not _said(phrase, task)]
    for text in texts:
        yield from (msg("finding_put_off", phrase, text) for phrase in phrases if _said(phrase, _CODE.sub(" ", text)))


# По границам слов: "separate pr" - еще и начало "separate process".
def _said(phrase: str, text: str) -> bool:
    """Tells whether a text has a phrase as whole words."""
    return re.search(rf"(?<!\w){re.escape(phrase)}(?!\w)", plain(text).casefold()) is not None
