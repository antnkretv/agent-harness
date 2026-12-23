"""Places of a workflow and steps of a place with the changes of the project config."""

from collections.abc import Iterator, Mapping, Sequence
from typing import Any, NamedTuple

from core.config.effective import Config
from core.lib.refusal import INVALID, Refusal
from core.registry.declarations import Owner

from ..messages import msg


class Way(NamedTuple):
    """Place or step with its transitions; without them it goes to the next one in the order and has no way for a failure.

    skip is where a place goes when it does not run."""

    item: Mapping[str, Any]
    next: list[str]
    on_failure: list[str]
    skip: list[str]


def section(config: Mapping[str, Any], workflow: str) -> Mapping[str, Any]:
    """Returns the config section of a workflow from the merged layers."""
    found: Mapping[str, Any] = config.get("workflows", {}).get(workflow, {})
    return found


def targets(item: Mapping[str, Any]) -> list[str]:
    """Returns where a success of a place or a step goes; empty means the next one in the order."""
    return [item["next"]] if "next" in item else [way["next"] for way in item.get("switch", [])]


def failures(item: Mapping[str, Any]) -> list[str]:
    """Returns where a failure of a place or a step goes; empty means nowhere."""
    found = item.get("onFailure", [])
    return [found] if isinstance(found, str) else [way["next"] for way in found]


def ways(items: Sequence[Mapping[str, Any]], changes: Mapping[str, Any]) -> list[Way]:
    """Returns places or steps in their order with the transitions of each.

    A transition to X enters through its inserts before. A success of X goes through its inserts after, so the transitions
    of X belong to the last of them; a failure of X goes past them."""
    before, after = changes.get("before", {}), changes.get("after", {})
    first = {name: found[0]["id"] for name, found in before.items()}

    def way(item: Mapping[str, Any], next_: list[str], inside: str | None = None, skip: list[str] | None = None) -> Way:
        # Из своей вставки к X идут прямо, иначе вставка входила бы сама в себя.
        def enter(names: list[str]) -> list[str]:
            return [name if name == inside else first.get(name, name) for name in names]

        return Way(item, enter(next_), enter(failures(item)), enter(next_ if skip is None else skip))

    found = []
    for item, following in zip(items, [*(item["id"] for item in items[1:]), "end"], strict=True):
        name, inserted = item["id"], after.get(item["id"], [])
        found += [way(extra, targets(extra), inside=name) for extra in before.get(name, [])]
        found.append(way(item, [], skip=targets(item) or [following]) if inserted else way(item, targets(item)))
        found += [way(extra, targets(extra) or (targets(item) if extra is inserted[-1] else [])) for extra in inserted]
    return found


def places(workflow: Mapping[str, Any], changes: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    """Returns places in the order of the run: the ones of the file and the ones the config inserts."""
    return [way.item for way in ways(workflow["stages"], changes)]


def stage_of(place: Mapping[str, Any]) -> str:
    """Returns the stage that stands in a place."""
    name: str = place.get("stage", place["id"])
    return name


def steps(stage: Mapping[str, Any], changes: Mapping[str, Any], place: str) -> list[Mapping[str, Any]]:
    """Returns steps of a stage in a place: the ones of the file and the ones the config inserts."""
    return [way.item for way in ways(stage["steps"], changes.get("stages", {}).get(place, {}))]


def workflows(owners: Mapping[str, Owner]) -> dict[str, Owner]:
    """Returns the owners that are workflows."""
    return {name: owner for name, owner in owners.items() if owner.kind == "workflow"}


def workflow_named(owners: Mapping[str, Owner], name: str) -> Owner:
    """Returns a workflow by name; reading its data refuses an unusable one."""
    known = workflows(owners)
    if name not in known:
        raise Refusal(INVALID, msg("workflow_unknown", name, ", ".join(known)))
    known[name].data
    return known[name]


def stages(config: Config, workflow: Owner) -> Iterator[tuple[Mapping[str, Any], Owner | None]]:
    """Iterates over places of a workflow with the owner of the stage; None when there is no such stage."""
    for place in places(workflow.data, section(config.values.tree, workflow.id)):
        yield place, config.owners.get(f"{workflow.id}.{stage_of(place)}")
