"""cicd.dispatch of GitLab CI: pipelines of one row of ah-run.yml, one for an item."""

import json

from core.api import ActionResult
from core.api.types import ApiError
from engine.api import workflows

from modules.cicd.types import DispatchIn, DispatchOut

from ..api import client, pipelines
from ..events import job
from ..files import runs
from ..messages import msg


def dispatch(i: DispatchIn) -> ActionResult[DispatchOut]:
    line = i.get("row") or _own_row()
    given = _inputs(line, i)
    branch = client.base()
    urls, causes = [], []
    for inputs in given:
        try:
            urls.append(pipelines.start(branch, {"variables": [
                {"key": "AH_ROW", "value": line}, {"key": "AH_INPUTS", "value": _text(inputs)}]})["web_url"])
        except ApiError as error:   # остальные элементы от него не зависят
            causes.append(str(error))
    if causes:
        raise ApiError(msg("gitlab_dispatch_failed", line, "; ".join(causes), ", ".join(urls) or "-"))
    return {"status": "success", "data": {"jobs": urls}}


def _own_row() -> str:
    if not (found := job.row()):
        raise ApiError(msg("gitlab_row_needed"))
    return found


# Элементы, которые дают одинаковые входы, - одна работа.
def _inputs(line: str, i: DispatchIn) -> list[dict[str, str]]:
    """Returns the inputs of every job."""
    row = runs.triggers().get(line)
    if row is None:
        raise ApiError(msg("gitlab_row_unknown", line))
    workflow = row.get("workflow", line)
    if workflow != i["workflow"]:
        raise ApiError(msg("gitlab_row_other", line, workflow, i["workflow"]))
    known = workflows.inputs(workflow, row.get("stage"))
    found: list[dict[str, str]] = []
    for item in i["items"]:
        if item and not item.keys() & known:   # задание повторило бы работу того, кто его начал
            raise ApiError(msg("gitlab_item_useless", line, ", ".join(item)))
        inputs = {name: value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
                  for name, value in {**i["inputs"], **item}.items() if name in known}
        if inputs not in found:
            found.append(inputs)
    return found


# Ссылку на переменную в значении GitLab раскрыл бы.
def _text(inputs: dict[str, str]) -> str:
    return json.dumps(inputs, ensure_ascii=False).replace("$", "\\u0024")
