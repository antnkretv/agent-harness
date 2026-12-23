"""Data the stages of a workflow share by name: their types, and whether every required value has a source before it is read."""

import re
import typing
from collections.abc import Collection, Iterator, Mapping, Sequence
from typing import Any, NamedTuple

from core.config.effective import Config
from core.registry import code
from core.registry.declarations import Owner
from core.registry.typecheck import short

from .inputs import always, short_type
from ..messages import msg
from .places import section, ways

# Что движок делает со значением сам и какой тип для этого нужен.
_KINDS = {"task": "string", "branch": "string", "failure": "StageFailure"}
_Places = Sequence[tuple[Mapping[str, Any], Owner | None]]


class _Fact(NamedTuple):
    """Value that is there whenever all these terms of a condition hold."""

    name: str
    terms: frozenset[str]


class _Flow:
    """What is written on every way to a place, by the names its stages declare."""

    def __init__(self, config: Config, workflow: Owner, places: _Places, off: Collection[str]) -> None:
        self._ways = ways(workflow.data["stages"], section(config.values.tree, workflow.id))
        self._stages = {place["id"]: stage.data if stage else {} for place, stage in places}
        self._off = off
        data = declared(config, workflow)
        self._failure = [name for name, spec in data.items() if spec.get("kind") == "failure"]
        self._elsewhere = {name for name, spec in data.items() if "input" in spec or spec.get("kind") == "failure"}
        self._cleared = {name for place in self._stages for name in self._writes(place, cleared=True)}
        inputs = workflow.data.get("inputs", {})
        self._given = [name for name, spec in data.items() if spec.get("input") in inputs and always(inputs[spec["input"]])]

    def present(self, place: Mapping[str, Any], inside: set[_Fact]) -> set[str]:
        """Returns names that have a value whenever the place runs."""
        terms = _terms(place.get("if"))
        return {fact.name for fact in inside if fact.terms <= terms} | self._implied(terms)

    def facts(self) -> Iterator[tuple[Mapping[str, Any], set[_Fact]]]:
        """Returns places the run may enter with the facts that hold on every way to them."""
        order = [way.item["id"] for way in self._ways]
        inside: dict[str, set[_Fact]] = {order[0]: _certain(self._given)}
        waiting = [0]
        while waiting:
            index = waiting.pop()
            way = self._ways[index]
            following = order[index + 1:index + 2]
            before = inside[way.item["id"]]
            if way.item["id"] in self._off:
                exits = [(way.skip or following, before)]
            else:
                ran, skipped = self._after(way.item, before)
                exits = [(way.next or following, ran), (way.on_failure, ran | _certain(self._failure))]
                exits += [(way.skip or following, skipped)] if "if" in way.item else []
            for target, facts in ((target, facts) for targets, facts in exits for target in targets if target in order):
                known = inside.get(target)
                inside[target] = facts if known is None else known & facts
                if inside[target] != known:
                    waiting.append(order.index(target))
        return ((way.item, inside[way.item["id"]]) for way in self._ways if way.item["id"] in inside and
                way.item["id"] not in self._off)

    def _writes(self, place: str, cleared: bool = False) -> set[str]:
        """Returns names a place gives a value to, or the ones it leaves without a value."""
        return {name for name, value in self._stages[place].get("writes", {}).items() if (value is None) == cleared}

    def _implied(self, terms: frozenset[str]) -> set[str]:
        """Returns names a condition itself proves: it asks about the value, or about the place that writes it."""
        found = set()
        for term in terms:
            if done := re.fullmatch(r'\.stages\.([a-z][a-z0-9-]*)\.outcome == "success"', term):
                found |= self._writes(done[1]) - self._cleared if done[1] in self._stages else set()
            if there := re.fullmatch(r"\.data\.([a-z][a-z0-9-]*)(?: != null)?", term):
                found.add(there[1])
                # Значение пишет только место, поэтому есть и все, что оно пишет вместе с ним.
                writers = [self._writes(place) for place in self._stages if there[1] in self._writes(place)]
                found |= set.intersection(*writers) if writers and there[1] not in self._elsewhere else set()
        return found

    def _after(self, place: Mapping[str, Any], inside: set[_Fact]) -> tuple[set[_Fact], set[_Fact]]:
        """Returns the facts after a place that ran and after a place that was skipped."""
        name, terms = place["id"], _terms(place.get("if"))
        gives, clears = self._writes(name), self._writes(name, cleared=True)
        under = {_Fact(given, terms) for given in gives} if terms else set()
        ran = {fact for fact in inside | _certain(self.present(place, inside)) if fact.name not in clears}
        return ran | _certain(gives) | under, inside | under


def declared(config: Config, workflow: Owner) -> dict[str, Mapping[str, Any]]:
    """Returns the data of a workflow by name with the ones the project adds for its own stages."""
    return {**section(config.values.tree, workflow.id).get("data", {}), **workflow.data.get("data", {})}


def hint(workflow: Owner, spec: Mapping[str, Any]) -> Any:
    """Returns the type of the data; types.py of the workflow gives the ones without a short notation."""
    path = workflow.dir / "types.py"
    return short(spec["type"], code.file(workflow, path) if path.is_file() else None)


def fields(hint_: Any) -> Collection[str] | None:
    """Returns the fields a value of the type has; None when the type does not tell them."""
    if typing.is_typeddict(hint_):
        return typing.get_type_hints(hint_)
    return () if hint_ in (str, int, bool) or typing.get_origin(hint_) is typing.Literal else None


def known_fields(config: Config, workflow: Owner) -> dict[str, Collection[str] | None]:
    """Returns the names of the data with the fields an expression may read."""
    return {name: None if _sound(workflow, spec) else fields(hint(workflow, spec))
            for name, spec in declared(config, workflow).items()}


def section_problems(config: Config, workflow: Owner, file: str) -> Iterator[str]:
    """Checks the data section of a workflow and the one of its config."""
    own, inputs = workflow.data.get("data", {}), workflow.data.get("inputs", {})
    added = section(config.values.tree, workflow.id).get("data", {})
    yield from (msg("data_taken", f"workflows.{workflow.id}.data.{name}") for name in added if name in own)
    taken: dict[str, str] = {}
    for name, spec in declared(config, workflow).items():
        where = f"{file}: data.{name}" if name in own else f"workflows.{workflow.id}.data.{name}"
        if why := _sound(workflow, spec):
            yield msg("data_type_unknown", where, spec["type"], why)
        if (given := spec.get("input")) is not None:
            if given not in inputs:
                yield msg("input_unknown", f"{where}.input: {given}")
            elif short_type(inputs[given]) != spec["type"]:
                yield msg("data_type_other", where, short_type(inputs[given]))
        if spec.get("file") and spec["type"] != "string":
            yield msg("data_type_other", where, "string")
        if kind := spec.get("kind"):
            if spec["type"] != _KINDS[kind]:
                yield msg("data_type_other", where, _KINDS[kind])
            if taken.setdefault(kind, name) != name:
                yield msg("data_kind_twice", where, kind, taken[kind])


def stage_problems(stage: Owner, names: Collection[str]) -> Iterator[str]:
    """Checks the names a stage reads and writes."""
    file, reads = stage.dir / "stage.yaml", stage.data.get("reads", {})
    yield from (f"{file}: {part}.{msg('data_unknown', name)}" for part in ("reads", "writes")
                for name in stage.data.get(part, {}) if name not in names)
    # Флаг запуска одного места называл бы и вход, и данные.
    yield from (f"{file}: inputs.{msg('data_and_input', name)}" for name in stage.data.get("inputs", {}) if name in reads)


def source_problems(config: Config, workflow: Owner, places: _Places, off: Collection[str], file: str) -> Iterator[str]:
    """Names data a place requires while a way to it leaves them without a value; off are places that do not run."""
    flow = _Flow(config, workflow, places, off)
    stages = {place["id"]: stage for place, stage in places}
    for place, facts in flow.facts():
        stage = stages[place["id"]]
        present = flow.present(place, facts)
        yield from (f"{file}: {place['id']}: {msg('data_missing', name)}"
                    for name, need in (stage.data.get("reads", {}) if stage else {}).items()
                    if need == "required" and name not in present)


def _terms(condition: str | None) -> frozenset[str]:
    """Returns the terms a condition joins with &&; a condition with a choice or brackets is one term."""
    text = " ".join((condition or "")[3:-2].split())
    if not text:
        return frozenset()
    return frozenset([text] if re.search(r"\|\||[?(]", text) else (term.strip() for term in text.split("&&")))


def _certain(names: Collection[str]) -> set[_Fact]:
    return {_Fact(name, frozenset()) for name in names}


def _sound(workflow: Owner, spec: Mapping[str, Any]) -> str | None:
    """Returns why the type cannot be used; None when it can."""
    try:
        hint(workflow, spec)
    except Exception as error:   # types.py пишет и проект
        return code.failure(error)
    return None
