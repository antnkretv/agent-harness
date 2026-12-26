"""notify.event: delivers a journal event to the extensions the config names for it."""

from core.api import ActionResult, EmittedEvent, call, config
from core.api.types import Empty
from engine.api.types import EventIn

from ..types import NotifyFailed, NotifySent


def event(i: EventIn) -> ActionResult[Empty]:
    type_ = i["event"]["type"]
    events: list[EmittedEvent] = []
    for name in config.settings("notify").get(type_, []):
        extension = f"notify.{name}"
        result = call("notify.send", i, extension)
        if result["status"] == "success":
            sent: NotifySent = {"event": type_, "extension": extension, "target": result["data"]["target"]}
            events.append({"type": "notify/notify.sent", "data": {**sent}})
        elif result["status"] != "failure":
            cause = result["cause"] if result["status"] == "error" else result["status"]
            failed: NotifyFailed = {"event": type_, "extension": extension, "cause": cause}
            events.append({"type": "notify/notify.failed", "data": {**failed}})
    return {"status": "success", "data": {}, "events": events}
