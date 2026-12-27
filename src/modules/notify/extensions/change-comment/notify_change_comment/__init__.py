"""Code of the extension notify.change-comment."""

from typing import Any

from core.api import ActionResult, call, config
from engine.api.types import Event, EventIn
from modules.notify.types import SendOut


def send(i: EventIn) -> ActionResult[SendOut]:
    event = i["event"]
    known = {**event.get("task", {}), **event["data"]}
    if "change" in known:
        number = known["change"]   # 0 - PR нет
    elif event.get("branch"):
        found = call("git.get-change", {"branch": event["branch"]})
        if found["status"] != "success":
            return found
        number = found["data"]["number"]
    else:
        number = None
    if not number:
        return {"status": "failure", "findings": []}
    # Блок описания следующее событие заменяет. Комментарий - нет: об обновленном комментарии никто не узнал бы.
    marker = f"ah-notify-{event['type']}"
    described = config.settings("notify.change-comment")["mode"] == "description"
    result = call("git.comment", {
        "number": number,
        **({"marker": marker, "place": "description"} if described else {"marker": f"{marker}-{event['time']}"}),
        "template": "notify.change-comment/event",
        "slots": {"text": i["text"], "data": _details(event)},
    })
    if result["status"] != "success":
        return result
    return {"status": "success", "data": {"target": result["data"]["id"]}}


def _details(event: Event) -> list[dict[str, Any]]:
    """Returns the place and the data of an event, a long text as its tail, without what the engine keeps for the journal."""
    place = {name: value for name, value in event.items() if name in ("workflow", "stage")}
    kept = ("config", "snapshot", "files") if event["type"].startswith("engine/") else ()
    return [{name: value["tail"] if isinstance(value, dict) and "tail" in value else value}
            for name, value in {**place, **event["data"]}.items() if name not in kept]
