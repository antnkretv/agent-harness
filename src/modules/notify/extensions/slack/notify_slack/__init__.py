"""Code of the extension notify.slack."""

import html
import json
import re
from collections.abc import Mapping
from contextlib import suppress
from typing import Any

from core.api import ActionResult, config, context, http
from engine.api import journal
from engine.api.types import Event, EventIn, NoRun
from modules.notify.types import SendOut

_API = "https://slack.com/api/"
_LINK = re.compile(r"\[([^\]\n]+)\]\(([^)\s]+)\)")
_BOLD = re.compile(r"\*\*([^*\n]+)\*\*")
_ICONS = {"finished": ":white_check_mark:", "failed": ":x:"}
_TIMEOUT = 5   # на все расширения маршрута у события 10 секунд


def send(i: EventIn) -> ActionResult[SendOut]:
    settings, event = config.settings("notify.slack"), i["event"]
    if not settings.get("token"):
        return {"status": "failure", "findings": []}
    channel = _channel(settings, event["type"])
    icon = _ICONS.get(re.split(r"[./]", event["type"])[-1], "")
    text = context.render("notify.slack/event", {"text": f"{icon} {i['text']}".strip(), "data": _details(event)})
    message = {"channel": channel, "text": _mrkdwn(text)}
    if thread := _thread(settings, event["run"], channel):
        message["thread_ts"] = thread
    answer = http.request("POST", f"{_API}chat.postMessage", body=message, timeout=_TIMEOUT,
                          headers={"Authorization": f"Bearer {settings['token']}", "Content-Type": "application/json; charset=utf-8"})
    try:
        told = json.loads(answer["body"])
    except ValueError:
        told = {}
    if not told.get("ok"):
        return {"status": "error", "cause": f"chat.postMessage: {told.get('error') or answer['status']}"}
    return {"status": "success", "data": {"target": message.get("thread_ts", told["ts"])}}


def _channel(settings: Mapping[str, Any], type_: str) -> str:
    return str(settings.get("channels", {}).get(type_) or settings["channel"])


def _details(event: Event) -> list[dict[str, Any]]:
    """Returns the place and the data of an event, a long text as its tail, without what the engine keeps for the journal."""
    place = {name: value for name, value in event.items() if name in ("workflow", "stage", "branch")}
    kept = ("config", "snapshot", "files") if event["type"].startswith("engine/") else ()
    return [{name: value["tail"] if isinstance(value, dict) and "tail" in value else value}
            for name, value in {**place, **event["data"]}.items() if name not in kept]


# Slack разбирает &, < и > сам: без замены <!channel> из текста позвал бы весь канал.
def _mrkdwn(text: str) -> str:
    """Turns Markdown into the markup of Slack."""
    return _BOLD.sub(r"*\1*", _LINK.sub(r"<\2|\1>", html.escape(text, quote=False)))


# Журнал отдает события вне этапа и этапа, который еще идет: сообщения других и уже законченного здесь не видны.
def _thread(settings: Mapping[str, Any], run: str, channel: str) -> str | None:
    """Returns the first message of the run in the channel the stage sees."""
    with suppress(NoRun):
        for sent in journal.read(run=run, types=["notify/notify.sent"]):
            data = sent["data"]
            if data["extension"] == "notify.slack" and _channel(settings, data["event"]) == channel:
                return str(data["target"])
    return None
