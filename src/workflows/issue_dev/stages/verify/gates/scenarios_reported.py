"""Gate issue-dev.verify/scenarios-reported: every scenario of the chosen kinds has a result, a failed one has evidence."""

from collections.abc import Iterator
from pathlib import PurePosixPath

from core.api import GateResult
from engine.api.types import StepGateInput

from ....gates.kinds import chosen, scenarios
from ....gates.result import result
from ....messages import msg


def gate(input: StepGateInput) -> GateResult:
    return result(input["gate"], _problems(input))


def _problems(input: StepGateInput) -> Iterator[str]:
    for name, kind in chosen().items():
        if "agent" not in kind:
            continue
        results = {item.get("id"): item for item in input["report"]["data"]["scenarios"] if item.get("kind") == name}
        directory = kind["agent"]["scenarios"]
        # Состав внешнего источника знает только роль tester.
        wanted = [PurePosixPath(file).stem for file in scenarios(directory)] if "://" not in directory else list(results)
        if not wanted:
            yield msg("scenarios_none", name, directory)
        for id_ in wanted:
            found = results.get(id_, {})
            if "status" not in found:
                yield msg("scenario_no_result", name, id_)
            elif found["status"] == "failed" and not found.get("evidence"):
                yield msg("scenario_no_evidence", name, id_)
