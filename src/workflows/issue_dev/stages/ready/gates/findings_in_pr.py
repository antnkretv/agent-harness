"""Gate issue-dev.ready/findings-in-pr: the PR puts nothing off when its findings are fixed in it."""

import re
from collections.abc import Iterator

from core.api import GateResult, config
from engine.api import data
from engine.api.types import StepGateInput

from ....gates.result import result
from ....messages import msg
from ....types import ChangeText

_PHRASES = (
    "не чинилось", "вне объема", "вне scope", "вне скоупа", "не входит в scope", "выходит за рамки", "за рамками", "не в этом pr", "не в текущем pr",
    "отдельным pr", "отдельного pr", "следующим pr", "отдельная задача", "отдельной задачей", "отдельной задачи", "отдельную задачу", "отложено в задачу",
    "отложена в задачу", "вынесено в задачу", "записано в задачу", "записаны в задачу", "на потом", "в следующей итерации",
    "out of scope", "separate pr", "next pr", "separate issue", "follow-up",
)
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
    for text in texts:
        own = " ".join(_CODE.sub(" ", text).casefold().split())
        yield from (msg("finding_put_off", phrase, text) for phrase in _PHRASES if phrase in own)
