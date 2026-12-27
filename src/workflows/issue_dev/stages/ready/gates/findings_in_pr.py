"""Gate issue-dev.ready/findings-in-pr: the PR puts nothing off when its findings are fixed in it."""

import re
from collections.abc import Iterator

from core.api import GateResult, config, context
from engine.api import data
from engine.api.types import StepGateInput

from ....gates.result import result
from ....messages import msg
from ....types import ChangeText

_CODE = re.compile(r"```.*?```|`[^`]*`|^\s*>.*?$", re.DOTALL | re.MULTILINE)


def gate(input: StepGateInput) -> GateResult:
    return result(input["gate"], _problems(input))


# При separate-pr и report PR сам называет находку, а об отсрочке, которую решил человек, PR говорит при любой настройке.
def _problems(input: StepGateInput) -> Iterator[str]:
    if config.get("workflows.issue-dev.settings.findings") in ("separate-pr", "report") or \
            any(item["status"] == "deferred" for item in input["requirements"]):
        return
    message: ChangeText | None = data.read("message")
    texts = [message["title"], *message["slots"].values()] if message else []
    texts += (item.get("answer", "") for item in input["report"]["data"]["threads"])
    # Шаблон, а не код: проект, который пишет PR на другом языке, дает свои слова.
    phrases = [phrase.casefold() for phrase in context.render("issue-dev.ready/deferral", {}).splitlines() if phrase]
    for text in texts:
        own = " ".join(_CODE.sub(" ", text).casefold().split())
        # По границам слов: "separate pr" - еще и начало "separate process".
        yield from (msg("finding_put_off", phrase, text) for phrase in phrases if re.search(rf"(?<!\w){re.escape(phrase)}(?!\w)", own))
