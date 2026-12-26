"""cicd.event: jobs of the triggers rows that wait for an event of the journal."""

import json

from core.api import ActionResult
from core.api.types import ApiError, Empty
from engine.api.types import EventIn

from ..jobs import rows
from ..jobs.calls import ask
from ..types import DispatchIn, Trigger


def event(i: EventIn) -> ActionResult[Empty]:
    causes = []
    for line, row in rows.triggers().items():
        if row["on"] == "event" and row["event"] == i["event"]["type"]:
            try:
                ask("cicd.dispatch", _job(line, row, i))
            except ApiError as error:   # остальные строки от нее не зависят
                causes.append(f"{line}: {error}")
    if causes:
        raise ApiError("; ".join(causes))
    return {"status": "success", "data": {}}


def _job(line: str, row: Trigger, i: EventIn) -> DispatchIn:
    """Returns the job of a row."""
    given = rows.inputs(line, row, i["event"]["data"])
    return {"workflow": rows.workflow(line, row), "row": line, "items": [{}], "inputs": {
        name: value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
        for name, value in given.items() if value is not None}}
