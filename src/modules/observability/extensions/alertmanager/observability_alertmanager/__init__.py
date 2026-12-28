"""Code of the extension observability.alertmanager."""

import json
from collections.abc import Mapping
from typing import Any
from urllib.parse import urlencode

from core.api import ActionResult, config, http
from core.api.types import ApiError
from modules.observability.types import Alert, AlertsIn, AlertsOut

_TIMEOUT = 15   # секунд на попытку: core.api.http повторяет чтение дважды
_CAUSE = 500


def alerts(i: AlertsIn) -> ActionResult[AlertsOut]:
    own = config.settings("observability.alertmanager")
    environment, key = i.get("environment"), i.get("alert")
    found = []
    for item in _read(own, "/api/v2/alerts", {"filter": i.get("matchers", [])}):
        alert = _alert(own, item)
        wanted = alert["alert"] == key if key else item["status"]["state"] == "active"
        if wanted and (not environment or alert["labels"].get("environment", environment) == environment):
            found.append(alert)
    return {"status": "success", "data": {"alerts": found}}


def _read(own: Mapping[str, Any], path: str, asked: Mapping[str, Any]) -> Any:
    """Returns the JSON answer of the API."""
    headers = {"Authorization": f"Bearer {own['token']}"} if own.get("token") else {}
    answer = http.request("GET", f"{own['url'].rstrip('/')}{path}?{urlencode(asked, doseq=True)}", headers=headers, timeout=_TIMEOUT)
    if answer["status"] != 200:
        raise ApiError(f"{answer['status']} {answer['body'][:_CAUSE].decode(errors='replace').strip()}")
    return json.loads(answer["body"])


def _alert(own: Mapping[str, Any], item: Mapping[str, Any]) -> Alert:
    # API v2 отдает только незавершенные алерты, поэтому resolved здесь не бывает.
    alert: Alert = {"alert": _key(own, item["labels"]), "fingerprint": item["fingerprint"], "labels": item["labels"],
                    "annotations": item["annotations"], "startsAt": item["startsAt"], "status": "firing"}
    if item.get("generatorURL"):
        alert["url"] = item["generatorURL"]
    return alert


def _key(own: Mapping[str, Any], labels: Mapping[str, str]) -> str:
    group = labels.get(own.get("group", ""))
    return "/".join((labels.get("alertname", ""), labels.get(own["component"], "-"), *([group] if group else [])))
