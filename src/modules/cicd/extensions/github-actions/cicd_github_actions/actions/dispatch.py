"""cicd.dispatch of GitHub Actions: jobs of one row of ah-run.yml, one for an item."""

import hashlib
import json
import os

from core.api import ActionResult
from core.api.types import ApiError
from engine.api import workflows

from modules.cicd.types import DispatchIn, DispatchOut

from ..api import client, jobs
from ..events import payload
from ..files import runs
from ..messages import msg


def dispatch(i: DispatchIn) -> ActionResult[DispatchOut]:
    line = i.get("row") or _own_row()
    given = _inputs(line, i)
    branch = client.default_branch()
    urls, causes = [], []
    for inputs in given:
        body = json.dumps({"row": line, "id": _id(inputs), "inputs": inputs}, ensure_ascii=False)
        try:
            urls.append(jobs.start("ah-run.yml", branch, {"ah-dispatch": body})["html_url"])
        except ApiError as error:   # остальные элементы от него не зависят
            causes.append(str(error))
    if causes:
        raise ApiError(msg("github_dispatch_failed", line, "; ".join(causes), ", ".join(urls) or "-"))
    return {"status": "success", "data": {"jobs": urls}}


def _own_row() -> str:
    if not os.environ.get("GITHUB_JOB") or not payload.trusted(payload.read()):
        raise ApiError(msg("github_row_needed"))
    return os.environ["GITHUB_JOB"]


# Элементы, которые дают одинаковые входы, - одна работа.
def _inputs(line: str, i: DispatchIn) -> list[dict[str, str]]:
    """Returns the inputs of every job."""
    row = runs.triggers().get(line)
    if row is None:
        raise ApiError(msg("github_row_unknown", line))
    workflow = row.get("workflow", line)
    if workflow != i["workflow"]:
        raise ApiError(msg("github_row_other", line, workflow, i["workflow"]))
    known = workflows.inputs(workflow, row.get("stage"))
    found: list[dict[str, str]] = []
    for item in i["items"]:
        if item and not item.keys() & known:   # задание повторило бы работу того, кто его начал
            raise ApiError(msg("github_item_useless", line, ", ".join(item)))
        inputs = {name: value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
                  for name, value in {**i["inputs"], **item}.items() if name in known}
        if inputs not in found:
            found.append(inputs)
    return found


# Группа concurrency держит в очереди одно задание, поэтому у разной работы группы разные.
def _id(inputs: dict[str, str]) -> str:
    return hashlib.sha256(json.dumps(inputs, sort_keys=True).encode()).hexdigest()[:12]
