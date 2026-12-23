"""Checks before the first step of a run: what the workflow, one place or a skip of places needs."""

from collections.abc import Iterator, Mapping, Sequence
from typing import Any, NoReturn

from core.config.effective import Config
from core.install.checks import required_modules
from core.lib.refusal import INVALID, UNAVAILABLE, Refusal
from core.registry.declarations import Owner, running
from core.registry.typecheck import problem

from ..definition import data
from ..definition.checks import problems
from ..definition.expressions import input_of, is_expression, paths
from ..definition.inputs import input_expects, input_needs, input_problem, input_values, short_type, typed
from ..definition.places import section, stage_of, stages
from ..messages import msg

_Places = Sequence[tuple[Mapping[str, Any], Owner | None]]


def check(config: Config, workflow: Owner, inputs: Mapping[str, object], *, stage: str | None = None,
          skip: Sequence[str] = ()) -> None:
    """Refuses a run that lacks something, with the first reason.

    With stage only that place runs, and inputs are the ones of its stage and the data it reads; skip names places or
    stages. A text stands for a value of the type of its input."""
    found = list(stages(config, workflow))
    wrong = [*required_modules(config), *problems(config, workflow, [item["id"] for name in skip for item in _named(found, name)])]
    for _, item in found:
        if item:
            item.data
    if stage is None:
        declared = workflow.data.get("inputs", {})
        given = typed({name: short_type(spec) for name, spec in declared.items()}, inputs)
        wrong += [*_input_problems(declared, given), *input_expects(declared, input_values(config, workflow, given)),
                  *input_needs(config, workflow, given)]
    else:
        wrong += _place_problems(config, workflow, *_one_place(found, stage), inputs)
    wrong += _skip_problems(found, skip)
    if wrong:
        raise Refusal(INVALID, wrong[0])


def refuse_without_runner() -> NoReturn:
    """Refuses what only the runner of stages can do: the release has none yet."""
    release = running()
    for name in ("events", "hooks"):
        release.declaration(f"engine/{name}.json", f"module#/$defs/{name}")
    raise Refusal(UNAVAILABLE, msg("engine_missing", release.dir.name))


def _named(found: _Places, name: str) -> list[Mapping[str, Any]]:
    """Returns places a name to skip stands for: a stage name means every place of the stage."""
    return [place for place, _ in found if name in (place["id"], stage_of(place))]


def _input_problems(declared: Mapping[str, Any], given: Mapping[str, Any]) -> list[str]:
    found = (input_problem(declared, name, value, f"--{name}") for name, value in given.items())
    return [text for text in found if text]


def _place_problems(config: Config, workflow: Owner, place: Mapping[str, Any], stage: Owner,
                    flags: Mapping[str, object]) -> Iterator[str]:
    """Names what a run of one place lacks: other places do not run, so neither their data nor their outcome counts."""
    # Данные прошлого запуска задачи добавит исполнитель: без него хранилища нет.
    inputs, reads = stage.data.get("inputs", {}), stage.data.get("reads", {})
    declared = {name: spec for name, spec in data.declared(config, workflow).items() if name in reads}
    types = {name: short_type(spec) for name, spec in inputs.items()} | {name: spec["type"] for name, spec in declared.items()}
    given = typed(types, flags)
    changes = section(config.values.tree, workflow.id).get("stages", {}).get(place["id"], {})
    passed = {**place.get("with", {}), **changes.get("with", {})}
    # Нужный модуль называет вход workflow, поэтому флаг засчитан входу, который место передает без изменений или который дает данные.
    same = {name: given[key] for key, value in passed.items() if key in given and (name := input_of(value))}
    same |= {spec["input"]: given[name] for name, spec in declared.items() if name in given and "input" in spec}
    run = input_values(config, workflow, same)
    values: dict[str, Any] = {name: run.get(spec.get("input", "")) for name, spec in declared.items()}
    for name, spec in inputs.items():
        value = passed.get(name)
        if name not in given and "default" not in spec and (
                value is None or any(path.root in ("stages", "data") for path in paths(value))):
            yield msg("input_missing", f"--{name}")
        # Значение выражения посчитает запуск.
        values[name] = spec.get("default") if value is None else run.get(input_of(value) or "") if is_expression(value) else value
    values |= given
    yield from (msg("data_not_given", name) for name, need in reads.items()
                if need == "required" and values.get(name) in (None, ""))
    yield from _input_problems(inputs, {name: value for name, value in given.items() if name not in declared})
    for name in (name for name in given if name in declared):
        text = problem(given[name], data.hint(workflow, declared[name]), f"--{name}")
        if text:
            yield text
    yield from input_expects(inputs, values)
    yield from input_needs(config, workflow, same)


def _one_place(found: _Places, name: str) -> tuple[Mapping[str, Any], Owner]:
    """Returns the place of --stage with its stage."""
    if not name:
        raise Refusal(INVALID, msg("name_empty", "--stage"))
    place, stage = next((item for item in found if item[0]["id"] == name), (None, None))
    if place is None:
        raise Refusal(INVALID, msg("place_none", "--stage", name, ", ".join(item["id"] for item, _ in found)))
    if stage is None:
        raise Refusal(INVALID, f"--stage {name}: {msg('stage_unknown', stage_of(place))}")
    return place, stage


def _skip_problems(found: _Places, names: Sequence[str]) -> Iterator[str]:
    """Names places --skip may not turn off."""
    for name in names:
        if not name:
            yield msg("name_empty", "--skip")
            continue
        named = _named(found, name)
        if not named:
            yield msg("place_none", "--skip", name, ", ".join(place["id"] for place, _ in found))
        yield from (msg("place_required", f"--skip {name}", place["id"]) for place in named if not place.get("optional"))
