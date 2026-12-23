"""Places of a workflow and steps of a place with the changes of the project config."""

from collections.abc import Iterator, Mapping, Sequence
from typing import Any

from core.config.effective import Config
from core.registry.declarations import Owner


def section(config: Mapping[str, Any], workflow: str) -> Mapping[str, Any]:
    """Returns the config section of a workflow from the merged layers."""
    found: Mapping[str, Any] = config.get("workflows", {}).get(workflow, {})
    return found


def _with_inserts(items: Sequence[Mapping[str, Any]], changes: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    before, after = changes.get("before", {}), changes.get("after", {})
    return [found for item in items for found in (*before.get(item["id"], []), item, *after.get(item["id"], []))]


def places(workflow: Mapping[str, Any], changes: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    """Returns places in the order of the run: the ones of the file and the ones the config inserts."""
    return _with_inserts(workflow["stages"], changes)


def stage_of(place: Mapping[str, Any]) -> str:
    """Returns the stage that stands in a place."""
    name: str = place.get("stage", place["id"])
    return name


def steps(stage: Mapping[str, Any], changes: Mapping[str, Any], place: str) -> list[Mapping[str, Any]]:
    """Returns steps of a stage in a place: the ones of the file and the ones the config inserts."""
    return _with_inserts(stage["steps"], changes.get("stages", {}).get(place, {}))


def workflows(owners: Mapping[str, Owner]) -> dict[str, Owner]:
    """Returns the owners that are workflows."""
    return {name: owner for name, owner in owners.items() if owner.kind == "workflow"}


def stages(config: Config, workflow: Owner) -> Iterator[tuple[Mapping[str, Any], Owner | None]]:
    """Iterates over places of a workflow with the owner of the stage; None when there is no such stage."""
    for place in places(workflow.data, section(config.values.tree, workflow.id)):
        yield place, config.owners.get(f"{workflow.id}.{stage_of(place)}")
