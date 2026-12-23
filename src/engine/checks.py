"""Checks of workflow files and of their config sections that schemas cannot express."""

import typing
from collections.abc import Collection, Iterator, Mapping
from typing import Any

from core.config.effective import Config
from core.context import texts
from core.refusal import Refusal
from core.registry.declarations import Owner
from core.registry.typecheck import problem, short

from .api.types import StageExprContext, WorkflowExprContext
from .expressions import is_expression, paths
from .inputs import default_problems, input_problem
from .messages import msg
from .places import section, stage_of, stages, steps

_ENDS = {"end", "fail"}


def _roots(context: type, **known: Collection[str]) -> dict[str, Collection[str] | None]:
    """Returns roots an expression may start with; None where the names under the root are not checked."""
    return {**dict.fromkeys(typing.get_type_hints(context)), **known}


def _repeated(items: Collection[Mapping[str, Any]], where: str) -> Iterator[str]:
    names = [item["id"] for item in items]
    yield from (f"{where}: {msg('id_twice', name)}" for name in dict.fromkeys(names) if names.count(name) > 1)


def _targets(item: Mapping[str, Any], known: Collection[str], where: str) -> Iterator[str]:
    found = [item.get("next"), item.get("onFailure"), *(way["next"] for way in item.get("switch", []))]
    yield from (f"{where}: {msg('target_unknown', name)}" for name in found if name and name not in {*known, *_ENDS})


def _declared(config: Config, kind: str, name: str) -> bool:
    """Tells whether the owner of a gate or an event declares it; a broken owner is a finding of its own."""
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


def _stage(config: Config, workflow: Owner, stage: Owner, place: str) -> Iterator[str]:
    """Checks steps of a stage in a place, the ones the config inserts included."""
    file = str(stage.dir / "stage.yaml")
    changes = section(config.values.tree, workflow.id)
    found = steps(stage.data, changes, place)
    given = [step.get("with", {}) for step in changes.get("stages", {}).get(place, {}).get("steps", {}).values()]
    names = {step["id"] for step in found}
    known = _roots(StageExprContext, inputs=stage.data.get("inputs", {}), steps=names)
    yield from default_problems(stage.data.get("inputs", {}), f"{file}: inputs")
    yield from _repeated(found, file)
    for step in found:
        where = f"{file}: {step['id']}"
        yield from _targets(step, names, where)
        yield from _step(config, step, where)
    for path in dict.fromkeys(paths([found, given, stage.data.get("outputs", {})])):
        allowed = known.get(path.root, ())
        if allowed is not None and path.name not in allowed:
            yield f"{file}: {msg('path_unknown', path._replace(field=''))}"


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


def _places(config: Config, workflow: Owner) -> Iterator[str]:
    file = str(workflow.dir / "workflow.yaml")
    changes = section(config.values.tree, workflow.id).get("stages", {})
    found = list(stages(config, workflow))
    outputs = {place["id"]: _outputs(stage) for place, stage in found}
    standing = [stage_of(place) for place, _ in found]
    yield from _repeated([place for place, _ in found], file)
    for place, stage in found:
        where = f"{file}: {place['id']}"
        yield from _targets(place, outputs, where)
        if stage is None:
            yield f"{where}: {msg('stage_unknown', stage_of(place))}"
            continue
        if place["id"] in standing and standing.count(place["id"]) > 1:
            yield f"{where}: {msg('place_named_as_stage')}"
        try:
            yield from _given(place, stage, changes.get(place["id"], {}), where)
            yield from _stage(config, workflow, stage, place["id"])
        except Refusal:   # негодный stage.yaml называет сам этап
            continue
    inputs = workflow.data.get("inputs", {})
    yield from default_problems(inputs, f"{file}: inputs")
    yield from (msg("input_unknown", f"{file}: inputs.{name}.expects.{value}.{other}") for name, spec in inputs.items()
                if isinstance(spec, dict) for value, others in spec.get("expects", {}).items()
                for other in others if other not in inputs)
    given = [{key: change.get(key) for key in ("with", "maxIterations")} for change in changes.values()]
    known = _roots(WorkflowExprContext, inputs=inputs, stages=outputs)
    for path in dict.fromkeys(paths([*(place for place, _ in found), *given, workflow.data.get("outputs", {}),
                                     workflow.data.get("task")])):
        allowed = known.get(path.root, ())
        fields = outputs.get(path.name) if path.root == "stages" and path.field else None
        if allowed is not None and path.name not in allowed or fields is not None and path.field not in fields:
            yield f"{file}: {msg('path_unknown', path)}"


def _outputs(stage: Owner | None) -> Collection[str] | None:
    """Returns outputs of a stage; None when its file cannot tell them."""
    try:
        return stage.data.get("outputs", {}) if stage else None
    except Refusal:
        return None


def _place_section(config: Config, workflow: Owner, place: Mapping[str, Any], stage: Owner,
                   change: Mapping[str, Any]) -> Iterator[str]:
    """Checks the config section of one place."""
    key = f"workflows.{workflow.id}.stages.{place['id']}"
    if change.get("enabled") is False and not place.get("optional"):
        yield msg("place_required", f"{key}.enabled", place["id"])
    names = {step["id"] for step in stage.data["steps"]}
    known = {"before": names, "after": names,
             "steps": {step["id"] for step in steps(stage.data, section(config.values.tree, workflow.id), place["id"])}}
    yield from (msg("step_unknown", f"{key}.{part}.{name}") for part, steps_ in known.items()
                for name in change.get(part, {}) if name not in steps_)
    for step, settings in change.get("steps", {}).items():
        for reviewer in settings.get("reviewers", []):
            name = reviewer if "/" in reviewer else f"{stage.id}/{reviewer}"
            try:
                if not texts.find(config, "prompt", name):
                    yield msg("reviewer_no_prompt", f"{key}.steps.{step}", name)
            except Refusal as refusal:
                yield str(refusal)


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


def problems(config: Config, workflow: Owner) -> list[str]:
    """Returns what is wrong in the files of a workflow, its stages and its config section."""
    return list(dict.fromkeys([*_places(config, workflow), *_section(config, workflow)]))
