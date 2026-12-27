"""Gate issue-dev.verify/tests-passed: commands of the chosen test kinds pass."""

import os

from core.api import GateResult, config, gates, process, secrets
from core.api.types import ApiError
from engine.api import context, data, journal
from engine.api.types import StepGateInput

from ....gates.kinds import chosen
from ....gates.result import result
from ....messages import msg
from ....types import RunKind


def gate(input: StepGateInput) -> GateResult:
    texts: list[str] = []
    for name, kind in chosen().items():
        if "run" not in kind:
            continue
        done = process.run(kind["run"], env=_environment(kind))
        found = gates.parse(input["gate"], kind["format"], secrets.mask(done["output"]), done["exitCode"])
        if found["status"] == "error":
            return {"gate": input["gate"], "status": "error", "cause": f"{name}: {found['cause']}"}
        if found["status"] == "failure":
            texts += (f"{name}: {finding['message']['text']}" for finding in found["findings"])
    return result(input["gate"], texts)


# Стенд, на котором стоит ветка, сильнее окружения вида.
def _environment(kind: RunKind) -> dict[str, str] | None:
    """Returns the environment of a command with the address of its stand, nothing for a kind without a stand."""
    if "env" not in kind:
        return None
    stand = context.current()["inputs"]["environment"]
    name = stand or kind["env"]
    # Отдельный запуск этапа без флага --task берет данные прошлого запуска, а там стенд мог быть другой.
    started, *resumed = [event["data"] for event in journal.read(types=["engine/run.started", "engine/run.resumed"])]
    named = started["sources"]["text"] != "config" or any("text" in change.get("inputs", {}) for change in resumed)
    url = data.read("address") if stand and (named or "stage" not in started) else None
    url = url or config.get(f"environments.{name}.url")
    # У стенда без адреса в данных стоит его имя.
    if not url or url == name or "${" in url:
        raise ApiError(msg("stand_no_address", name))
    return {**os.environ, "AH_URL": url}
