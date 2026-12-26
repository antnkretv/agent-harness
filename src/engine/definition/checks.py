"""Checks of workflow files and of their config sections that schemas cannot express."""

import typing
from collections.abc import Collection, Iterator, Mapping
from typing import Any

from core.config.effective import Config
from core.context import texts
from core.lib.json_schema import describe
from core.lib.refusal import Refusal
from core.registry.declarations import Owner
from core.registry.typecheck import problem, short

from . import data
from ..api.types import StageData, StageExprContext, StepData, WorkflowExprContext
from .expressions import FUNCTIONS, calls, is_expression, paths
from .inputs import default_problems, input_problem
from ..messages import msg
from .places import failures, section, short_name, stage_of, stages, steps, targets, workflows

_ENDS = {"end", "fail"}
_Fields = Mapping[str, Collection[str] | None]


# skipped - места, которые отключил флаг.
def problems(config: Config, workflow: Owner, skipped: Collection[str] = ()) -> list[str]:
    """Returns what is wrong in the files of a workflow, its stages and its config section."""
    return list(dict.fromkeys([*_places(config, workflow, skipped), *_section(config, workflow)]))


def _places(config: Config, workflow: Owner, skipped: Collection[str]) -> Iterator[str]:
    file = str(workflow.dir / "workflow.yaml")
    changes = section(config.values.tree, workflow.id).get("stages", {})
    found = list(stages(config, workflow))
    names = {place["id"] for place, _ in found}
    shared = data.known_fields(config, workflow)
    sound = True
    standing = [stage_of(place) for place, _ in found]
    yield from _repeated([place for place, _ in found], file)
    for place, stage in found:
        where = f"{file}: {place['id']}"
        yield from _targets(place, names, where)
        if stage is None:
            yield f"{where}: {msg('stage_unknown', stage_of(place))}"
            sound = False
            continue
        if place["id"] in standing and standing.count(place["id"]) > 1:
            yield f"{where}: {msg('place_named_as_stage')}"
        try:
            yield from _given(place, stage, changes.get(place["id"], {}), where)
            yield from _stage(config, workflow, stage, place["id"], shared)
        except Refusal:   # негодный stage.yaml называет сам этап
            sound = False
    inputs = workflow.data.get("inputs", {})
    flags = [*inputs, *(spec["alias"] for spec in inputs.values() if isinstance(spec, dict) and "alias" in spec)]
    yield from (f"{file}: inputs: alias: {msg('id_twice', name)}" for name in dict.fromkeys(flags) if flags.count(name) > 1)
    for other in workflows(config.owners).values():
        if other.id != workflow.id and (alias := short_name(workflow)) and alias in (other.id, short_name(other)):
            yield f"{file}: alias: {msg('id_twice', alias)}: {other.dir / 'workflow.yaml'}"
    yield from default_problems(inputs, f"{file}: inputs")
    yield from _expects(inputs, inputs, f"{file}: inputs")
    yield from data.section_problems(config, workflow, file)
    if sound:
        optional = {place["id"] for place, _ in found if place.get("optional")}
        off = {name for name, change in changes.items() if change.get("enabled") is False and name in optional}
        yield from data.source_problems(config, workflow, found, off, optional & {*skipped} - off, file)
    given = [{key: change.get(key) for key in ("with", "maxIterations")} for change in changes.values()]
    unknown = _unknown([[place for place, _ in found], given, workflow.data.get("outputs", {})], WorkflowExprContext,
                       inputs=dict.fromkeys(inputs), stages=dict.fromkeys(names, typing.get_type_hints(StageData)), data=shared)
    yield from (f"{file}: {text}" for text in unknown)


def _section(config: Config, workflow: Owner) -> Iterator[str]:
    """Checks the config section of a workflow."""
    key = f"workflows.{workflow.id}"
    changes = section(config.values.tree, workflow.id)
    own = {place["id"] for place in workflow.data["stages"]}
    found = {place["id"]: (place, stage) for place, stage in stages(config, workflow)}
    for part, names in (("before", own), ("after", own), ("stages", found.keys())):
        yield from (msg("place_unknown", f"{key}.{part}.{name}") for name in changes.get(part, {}) if name not in names)
    for name, change in changes.get("stages", {}).items():
        place, stage = found.get(name, ({}, None))
        try:
            if stage:
                yield from _place_section(config, workflow, place, stage, change)
        except Refusal:   # негодный stage.yaml называет сам этап
            continue
    for name, value in changes.get("inputs", {}).items():
        text = input_problem(workflow.data.get("inputs", {}), name, value, f"{key}.inputs.{name}")
        if text:
            yield text
    for name, value in changes.get("settings", {}).items():
        setting = workflow.settings.get(name)
        text = problem(value, short(setting["type"]), f"{key}.settings.{name}") if setting else \
            msg("workflow_setting_unknown", f"{key}.settings.{name}")
        if text:
            yield text


def _repeated(items: Collection[Mapping[str, Any]], where: str) -> Iterator[str]:
    names = [item["id"] for item in items]
    yield from (f"{where}: {msg('id_twice', name)}" for name in dict.fromkeys(names) if names.count(name) > 1)


def _targets(item: Mapping[str, Any], known: Collection[str], where: str) -> Iterator[str]:
    yield from (f"{where}: {msg('target_unknown', name)}" for name in (*targets(item), *failures(item))
                if name not in {*known, *_ENDS})


def _given(place: Mapping[str, Any], stage: Owner, changes: Mapping[str, Any], where: str) -> Iterator[str]:
    """Checks values a place gives to the inputs of its stage."""
    inputs = stage.data.get("inputs", {})
    given = {**place.get("with", {}), **changes.get("with", {})}
    yield from (msg("input_unknown", f"{where}.with.{name}") for name in given if name not in inputs)
    for name, spec in inputs.items():
        value = given.get(name)
        if value is None:
            text = None if "default" in spec else msg("input_missing", f"{where}.with.{name}")
        else:
            text = None if is_expression(value) else input_problem(inputs, name, value, f"{where}.with.{name}")
        if text:
            yield text


def _stage(config: Config, workflow: Owner, stage: Owner, place: str, shared: _Fields) -> Iterator[str]:
    """Checks steps of a stage in a place, the ones the config inserts included."""
    file = str(stage.dir / "stage.yaml")
    changes = section(config.values.tree, workflow.id)
    found = steps(stage.data, changes, place)
    settings = changes.get("stages", {}).get(place, {}).get("steps", {})
    given = [step.get("with", {}) for step in settings.values()]
    names = {step["id"] for step in found}
    inputs, reads = stage.data.get("inputs", {}), stage.data.get("reads", {})
    yield from default_problems(inputs, f"{file}: inputs")
    yield from _expects(inputs, {*inputs, *reads}, f"{file}: inputs")
    yield from data.stage_problems(stage, shared)
    yield from _repeated(found, file)
    for step in found:
        where = f"{file}: {step['id']}"
        yield from _targets(step, names, where)
        yield from _step(config, step, where)
        if step.get("uses") == "wait" and {**step, **settings.get(step["id"], {})}.get("retry"):
            yield f"{where}: {msg('wait_retry')}"
    unknown = _unknown([found, given, stage.data.get("writes", {})], StageExprContext, inputs=dict.fromkeys(inputs),
                       steps=dict.fromkeys(names, typing.get_type_hints(StepData)), data={name: shared.get(name) for name in reads})
    yield from (f"{file}: {text}" for text in unknown)


def _expects(inputs: Mapping[str, Any], known: Collection[str], where: str) -> Iterator[str]:
    yield from (msg("input_unknown", f"{where}.{name}.expects.{value}.{other}") for name, spec in inputs.items()
                if isinstance(spec, dict) for value, others in spec.get("expects", {}).items()
                for other in others if other not in known)


# known - имена под корнем и поля каждого, None - поля не проверяются.
def _unknown(values: Any, context: type, **known: _Fields) -> Iterator[str]:
    """Names unknown functions and paths nothing gives."""
    yield from (msg("function_unknown", name, ", ".join(FUNCTIONS)) for name in dict.fromkeys(calls(values)) if name not in FUNCTIONS)
    roots = typing.get_type_hints(context)
    for path in dict.fromkeys(paths(values)):
        names = known.get(path.root)
        found = path.root in roots and (names is None or path.name in names)
        allowed = names.get(path.name) if names and found else None
        if not found or allowed is not None and path.field and path.field not in allowed:
            yield msg("path_unknown", path)


def _place_section(config: Config, workflow: Owner, place: Mapping[str, Any], stage: Owner,
                   change: Mapping[str, Any]) -> Iterator[str]:
    """Checks the config section of one place."""
    key = f"workflows.{workflow.id}.stages.{place['id']}"
    if change.get("enabled") is False and not place.get("optional"):
        yield msg("place_required", f"{key}.enabled", place["id"])
    names = {step["id"] for step in stage.data["steps"]}
    found = {step["id"]: step for step in steps(stage.data, section(config.values.tree, workflow.id), place["id"])}
    known = {"before": names, "after": names, "steps": found}
    yield from (msg("step_unknown", f"{key}.{part}.{name}") for part, steps_ in known.items()
                for name in change.get(part, {}) if name not in steps_)
    for step, settings in change.get("steps", {}).items():
        yield from _agent_parameters(config, found.get(step, {}), settings, f"{key}.steps.{step}.with")
        for reviewer in settings.get("reviewers", []):
            name = reviewer if "/" in reviewer else f"{stage.id}/{reviewer}"
            try:
                if not texts.find(config, "prompt", name):
                    yield msg("reviewer_no_prompt", f"{key}.steps.{step}", name)
            except Refusal as refusal:
                yield str(refusal)


def _step(config: Config, step: Mapping[str, Any], where: str) -> Iterator[str]:
    """Names actions, gates, events and prompts of a step that nobody declares."""
    given = step.get("with", {})
    uses = step.get("uses", "")
    for action in filter(None, [uses if "." in uses else None, given.get("action") if uses == "wait" else None]):
        module, _, name = action.partition(".")
        declared = getattr(config.registry.release.modules.get(module), "actions", {})
        if name not in declared:
            yield f"{where}: {msg('action_unknown', action)}"
        elif ("input" if uses == "wait" else "with") not in (given if uses == "wait" else step):
            text = problem({}, short(declared[name]["in"], module), "with.input" if uses == "wait" else "with")
            yield from [f"{where}: {text}"] if text else []
    gates = [item if isinstance(item, str) else item["gate"] for item in step.get("acceptance", [])]
    gates += [given["id"]] if uses == "gate" and "id" in given else []
    yield from (f"{where}: {msg('gate_missing', gate)}" for gate in gates
                if gate != "checks" and not _declared(config, "gates", gate))
    event = given.get({"emit": "type", "wait": "event"}.get(uses, ""))
    if event and not _declared(config, "events", event):
        yield f"{where}: {msg('event_missing', event)}"
    for name in dict.fromkeys(filter(None, [step.get("report"), given.get("prompt") if uses == "agent" else None])):
        if not texts.find(config, "prompt", name):
            yield f"{where}: {msg('step_prompt_missing', name)}"


# Схема этапа видит только файл этапа, а null снимает параметр.
def _agent_parameters(config: Config, step: Mapping[str, Any], settings: Mapping[str, Any], where: str) -> Iterator[str]:
    """Checks parameters of an agent step together with the ones of the config."""
    if step.get("uses") != "agent" or not settings.get("with"):
        return
    given = {name: value for name, value in {**step["with"], **settings["with"]}.items() if value is not None}
    wrong = config.registry.release.schemas.check(given, "stage#/$defs/withAgent")
    if wrong:
        yield f"{where}: {describe(wrong)}"


# О негодном владельце говорит своя находка.
def _declared(config: Config, kind: str, name: str) -> bool:
    """Tells whether the owner of a gate or an event declares it."""
    prefix, _, key = name.partition("/")
    if prefix == "project":
        return isinstance(config.checks().get(name), dict)
    release = config.registry.release
    if kind == "events" and prefix in release.parts:
        file = f"{prefix}/events.json"
        return (release.dir / file).exists() and key in release.declaration(file, "module#/$defs/events")
    # Выключенный модуль гейт и событие тоже объявляет: чего не хватает запуску, говорит другая проверка.
    owner = config.owner(prefix) or release.modules.get(prefix) or release.extensions.get(prefix)
    try:
        return owner is not None and key in owner.data.get(kind, {})
    except Refusal:
        return True
