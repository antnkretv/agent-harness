"""Gate issue-dev.ready/findings-in-pr: the PR puts nothing off when its findings are fixed in it."""

import json
import re
from collections.abc import Iterable, Iterator
from typing import Any

from core.api import GateResult, config, context
from core.api import data as values
from engine.api import data, journal
from engine.api.types import StepGateInput

from ....gates.quotes import whole
from ....gates.result import result
from ....messages import msg
from ....types import ChangeText

_CODE = re.compile(r"```.*?```|`[^`]*`|^\s*>.*?$", re.DOTALL | re.MULTILINE)


def gate(input: StepGateInput) -> GateResult:
    return result(input["gate"], _problems(input))


# Об отсрочке, которую решил человек, PR говорит при любой настройке.
def _problems(input: StepGateInput) -> Iterator[str]:
    given = input["report"]["data"]
    if given["message"] and (wrong := values.problem(given["message"], ChangeText, "data.message")):
        yield wrong
        return
    if given["message"] and not given["message"]["title"].strip():
        yield msg("message_no_title")
    if (corrected := _corrected()) and corrected != data.read("message") and given["message"] in ({}, data.read("message")):
        yield msg("message_lost", json.dumps(corrected, ensure_ascii=False))
    if config.get("workflows.issue-dev.settings.findings") != "same-pr" or any(item["status"] == "deferred" for item in input["requirements"]):
        return
    message: ChangeText | None = given["message"] or data.read("message")
    texts = [message["title"], *message["slots"].values()] if message else []
    texts += (item.get("body", "") for item in given["threads"])
    # Шаблон, а не код: проект, который пишет PR на другом языке, дает свои слова.
    phrases = [phrase.casefold() for phrase in context.render("issue-dev.ready/deferral", {}).splitlines() if phrase]
    # Своими словами агент отсрочку себе не разрешит: цитаты требований сверены с задачей и ответами человека.
    human = [sentence for text in (input.get("task", ""), *(item["quote"] for item in input["requirements"])) for sentence in _sentences(text)]
    for text in texts:
        own = _sentences(_CODE.sub(" ", text))
        yield from (msg("finding_put_off", phrase, text) for phrase in phrases if any(_puts_off(phrase, sentence, human) for sentence in own))


# Исправленный текст этап отдает в данные только в конце. До него возможен новый заход на шаг, а после возврата запуска прежний отчет
# выражениям не виден, поэтому текст помнит журнал.
def _corrected() -> dict[str, Any]:
    """Returns the last text of the PR an accepted report of this visit to the stage has corrected."""
    found: dict[str, Any] = {}
    for event in journal.read(types=["engine/stage.started", "engine/step.finished"]):
        if event["type"] == "engine/stage.started":
            found = {}
        elif event.get("step") == "ready":
            found = event["data"]["output"]["message"] or found
    return {**found, "title": whole(found["title"]), "slots": {name: whole(text) for name, text in found["slots"].items()}} if found else {}


# Знаки внутри предложения не важны: "follow-up" и "follow up" - одно.
def _sentences(text: str) -> list[str]:
    """Returns the sentences of a text as lowercase words."""
    return [" ".join(re.findall(r"\w+", part.casefold())) for part in re.split(r"[.!?]+(?=\s|$)|\n\s*\n|\n(?=\s*[-*+#|])", text)]


# Предмет задачи - фраза вместе со словом после нее: "separate issue tracker". Без этого слова
# задача могла фразу и запретить.
def _puts_off(phrase: str, sentence: str, human: Iterable[str]) -> bool:
    """Tells whether a sentence has a phrase that does not name the subject of the task."""
    words = " ".join(re.findall(r"\w+", phrase))
    subjects = [found[0] for found in re.finditer(rf"\b{words}\b(?: \w+)?", sentence)]
    return any(subject == words or not any(f" {subject} " in f" {said} " for said in human) for subject in subjects)
