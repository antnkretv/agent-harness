"""Code of the extension notify.change-comment."""

from pathlib import Path
from typing import Any

from core.api import ActionResult, call, config
from core.api.messages import reader
from engine.api.types import Event, EventIn
from modules.notify.types import SendOut

msg = reader(Path(__file__).parents[1])


def send(i: EventIn) -> ActionResult[SendOut]:
    event = i["event"]
    mode = config.settings("notify.change-comment")["mode"]
    if mode == "description":
        return {"status": "error", "cause": msg("description_unsupported", mode)}
    number = event["data"].get("change")
    if not number:
        if not event.get("branch"):
            return {"status": "failure", "findings": []}
        found = call("git.get-change", {"branch": event["branch"]})
        if found["status"] != "success":
            return found
        number = found["data"]["number"]
    result = call("git.comment", {
        "number": number,
        "marker": f"<!-- ah:{event['type']}:{event['run']}:{event['time']} -->",
        "template": "notify.change-comment/event",
        "slots": {"text": i["text"], "data": _details(event)},
    })
    if result["status"] != "success":
        return result
    return {"status": "success", "data": {"target": result["data"]["id"]}}


def _details(event: Event) -> list[dict[str, Any]]:
    """Returns the place and the data of an event, a long text as its tail."""
    place = {name: value for name, value in event.items() if name in ("workflow", "stage")}
    return [{name: value["tail"] if isinstance(value, dict) and "tail" in value else value}
            for name, value in {**place, **event["data"]}.items()]
