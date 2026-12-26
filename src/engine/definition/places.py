"""Places of a workflow and steps of a place with the changes of the project config."""

from collections.abc import Iterator, Mapping, Sequence
from typing import Any, NamedTuple

from core.config.effective import Config
from core.lib.refusal import INVALID, Refusal
from core.registry.declarations import Owner

from ..messages import msg


# Без переходов - следующий по порядку, при падении идти некуда.
class Way(NamedTuple):
    """Place or step with its transitions."""

    item: Mapping[str, Any]
    next: list[str]
    on_failure: list[str]
    skip: list[str]             # куда идет место, которое не исполняется
    leads: Mapping[str, Any]    # чьи условия выбирают из next: у последней вставки - того, после кого она стоит
    passed: str                 # куда идет шаг, который не исполняется


def section(config: Mapping[str, Any], workflow: str) -> Mapping[str, Any]:
    """Returns the config section of a workflow from the merged layers."""
    found: Mapping[str, Any] = config.get("workflows", {}).get(workflow, {})
    return found


# Пусто - следующий по порядку.
def targets(item: Mapping[str, Any]) -> list[str]:
    """Returns where a success of a place or a step goes."""
    return [item["next"]] if "next" in item else [way["next"] for way in item.get("switch", [])]


def failures(item: Mapping[str, Any]) -> list[str]:
    """Returns where a failure of a place or a step goes."""
    found = item.get("onFailure", [])
    return [found] if isinstance(found, str) else [way["next"] for way in found]


# Переход к X входит через его вставки before. Успех X идет через вставки after, поэтому переходы X несет последняя из
# них, а падение X их минует.
def ways(items: Sequence[Mapping[str, Any]], changes: Mapping[str, Any]) -> list[Way]:
    """Returns places or steps in their order with the transitions of each."""
    before, after = changes.get("before", {}), changes.get("after", {})
    first = {name: found[0]["id"] for name, found in before.items()}

    def way(item: Mapping[str, Any], leads: Mapping[str, Any], passed: str, inside: str | None = None,
            skip: list[str] | None = None) -> Way:
        # Из своей вставки к X идут прямо, иначе вставка входила бы сама в себя.
        def enter(names: list[str]) -> list[str]:
            return [name if name == inside else first.get(name, name) for name in names]

        next_ = targets(leads)
        return Way(item, enter(next_), enter(failures(item)), enter(next_ if skip is None else skip), leads, *enter([passed]))

    found = []
    for item, following in zip(items, [*(item["id"] for item in items[1:]), "end"], strict=True):
        name, inserted = item["id"], after.get(item["id"], [])
        ahead = before.get(name, [])
        found += [way(extra, extra, then, inside=name) for extra, then in zip(ahead, _following(ahead, name), strict=True)]
        found.append(way(item, {}, following, skip=targets(item) or [following]) if inserted else way(item, item, following))
        found += [way(extra, item if extra is inserted[-1] and not targets(extra) else extra, then)
                  for extra, then in zip(inserted, _following(inserted, following), strict=True)]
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


# Негодный отказывает, когда читают его data; короткого имени у него нет.
def short_name(workflow: Owner) -> str | None:
    """Returns the short name of a workflow."""
    try:
        name: str | None = workflow.data.get("alias")
    except Refusal:
        return None
    return name


def find_workflow(owners: Mapping[str, Owner], name: str) -> Owner | None:
    """Returns a workflow by its full or short name."""
    known = workflows(owners)
    return known.get(name) or next((found for found in known.values() if short_name(found) == name), None)


def workflow_named(owners: Mapping[str, Owner], name: str) -> Owner:
    """Returns a sound workflow by its full or short name."""
    found = find_workflow(owners, name)
    if found is None:
        raise Refusal(INVALID, msg("workflow_unknown", name, ", ".join(workflows(owners))))
    found.data
    return found


# None - такого этапа нет.
def stages(config: Config, workflow: Owner) -> Iterator[tuple[Mapping[str, Any], Owner | None]]:
    """Iterates over places of a workflow with the owner of the stage."""
    for place in places(workflow.data, section(config.values.tree, workflow.id)):
        yield place, config.owners.get(f"{workflow.id}.{stage_of(place)}")


def _following(items: Sequence[Mapping[str, Any]], last: str) -> list[str]:
    """Returns what stands after each item."""
    return [*(item["id"] for item in items[1:]), last][:len(items)]
