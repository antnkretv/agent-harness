"""Texts the built-in workflows publish: what stages pass to templates fits the actions and is seen in the text."""

import json
import re
from collections.abc import Iterator
from typing import Any

import pytest

from core.context.texts import substitute
from core.lib import yaml
from core.registry.typecheck import problem, short
from engine.definition.expressions import paths
from tests.conftest import SRC

MODULES = {name: json.loads((SRC / f"modules/{name}/module.json").read_text(encoding="utf-8")) for name in ("git", "tracker")}
STAGES = {path.parent: yaml.load(path.read_text(encoding="utf-8")) for path in SRC.glob("workflows/*/stages/*/stage.yaml")}
FILLED = [(stage, step) for stage, data in STAGES.items() for step in data["steps"] if "slots" in step.get("with", {})]


def sample(type_: str, items: Any = None) -> Any:
    """Smallest value a field of a report may have."""
    if type_.startswith("list"):
        return [sample("map", items) if items else {"kind": "read", "path": "seen in evidence"}]
    if type_.startswith("map"):
        return {name: sample(kind) for name, kind in items.items()} if items else {"Body": "text"}
    return {"string": "seen in evidence", "bool": True, "int": 1}.get(type_)


def reported(stage: Any, step: str) -> Any:
    """Report of an agent step in the form of its contract; None for a step without one."""
    [found] = [item for item in STAGES[stage]["steps"] if item["id"] == step]
    if "report" not in found:
        return None
    text = (stage / "contracts" / f"{found['report'].rpartition('/')[2]}.md").read_text(encoding="utf-8")
    form = yaml.load(text.split("---")[1])["report"]
    return {name: sample(field["type"], field.get("items")) for name, field in form.items() if name != "common"}


def given(stage: Any, expression: str, seen: frozenset[str] = frozenset()) -> Iterator[Any]:
    """Values the reports of agents give an expression, through the data of the workflow too."""
    for path in paths(expression):
        fields = [name for name in path.rest.split(".") if name]
        if path.root == "steps" and fields[:1] == ["output"]:
            values, fields = [reported(stage, path.name)], fields[1:]
        elif path.root == "data" and path.name not in seen:
            values = [value for other, data in STAGES.items() if other.parent == stage.parent and data.get("writes", {}).get(path.name)
                      for value in given(other, data["writes"][path.name], seen | {path.name})]
        else:
            continue
        for value in values:
            for name in fields:
                value = value.get(name) if isinstance(value, dict) else None
            if value is not None:
                yield value


@pytest.mark.parametrize("stage, step", FILLED, ids=[f"{stage.name}.{step['id']}" for stage, step in FILLED])
def test_slots_of_a_step_fit_its_action_and_are_seen_in_the_text(stage, step):
    module, _, action = step["uses"].partition(".")
    takes = short(MODULES[module]["actions"][action]["in"], module).__annotations__["slots"]
    slots = step["with"]["slots"]
    values = [slots] if isinstance(slots, dict) else list(given(stage, slots))
    assert values
    assert not [text for value in values if (text := problem(value, takes, "slots"))]
    if template := step["with"].get("template"):
        text = (stage / "templates" / f"{template.rpartition('/')[2]}.md").read_text(encoding="utf-8")
        shown = substitute(text, values[0])
        assert "${" not in shown
        assert re.search("^- .*seen in evidence", shown, re.MULTILINE)
