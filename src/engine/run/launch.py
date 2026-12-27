"""Checks before the first step of a run: what the workflow, one place or a skip of places needs."""

from collections.abc import Collection, Iterator, Mapping, Sequence
from typing import Any, NamedTuple

from core.config.effective import Config
from core.context import git
from core.gates import gates
from core.lib.process import execute
from core.lib.refusal import INVALID, UNAVAILABLE, Refusal
from core.registry import calls, code
from core.registry.declarations import Extension, Owner, running
from core.registry.typecheck import problem

from ..definition import data
from ..definition.checks import problems
from ..definition.expressions import input_of, is_expression, paths
from ..definition.inputs import apart, input_expects, input_needs, input_problem, input_values, short_type, typed
from ..definition.places import section, stage_of, stages, steps
from ..messages import msg

_CONFIG = ".ah/config.yaml"
_FETCH = 120
_Places = Sequence[tuple[Mapping[str, Any], Owner | None]]


class Launch(NamedTuple):
    """Values a run goes with."""

    inputs: dict[str, Any]
    given: set[str]          # входы, которые назвал вызов
    data: dict[str, Any]     # с чего начинают данные
    skip: list[str]          # места из skip в порядке запуска
    flagged: list[str]       # данные, которые назвал вызов запуска одного места
    past: list[str]          # данные такого запуска, которые дал прошлый


class _Place(NamedTuple):
    """Values of a run of one place."""

    inputs: dict[str, Any]
    given: set[str]
    data: dict[str, Any]
    stage: Owner
    unset: list[str]              # обязательные входы без значения
    past: list[str]               # данные, которые дал прошлый запуск
    flags: Mapping[str, Any]
    same: dict[str, Any]          # входы workflow, которые заменяют флаги места
    values: Mapping[str, Any]


# Со stage идет только это место: входы - его этапа и данные, которые он читает. skip называет места или этапы, done - места,
# которые запуск уже прошел. last - данные прошлого запуска, флаг сильнее их. Текст заменяет значение по типу входа.
def check(config: Config, workflow: Owner, inputs: Mapping[str, object], *, stage: str | None = None, skip: Sequence[str] = (),
          done: Collection[str] = (), last: Mapping[str, Any] | None = None) -> Launch:
    """Refuses a run that lacks something, with the first reason, or returns its values."""
    check_release()
    found = list(stages(config, workflow))
    skipped = {item["id"] for name in skip for item in _named(found, name)}
    wrong = [*config.required_modules(), *problems(config, workflow, [name for name in skipped if name not in done])]
    for _, item in found:
        if item:
            item.data
    flagged: list[str] = []
    past: list[str] = []
    if stage is None:
        declared = workflow.data.get("inputs", {})
        given = typed({name: short_type(spec) for name, spec in declared.items()}, inputs)
        values = input_values(config, workflow, given)
        wrong += _input_problems(declared, given)
        wrong += [msg("input_missing", f"--{name}") for name, value in values.items() if value is None]
        wrong += [*input_expects(declared, values), *input_needs(config, workflow, given)]
        named = set(given)
        first = {name: values[source] for name, source in data.from_inputs(data.declared(config, workflow), alone=False).items()
                 if values.get(source) not in (None, "")}
    else:
        place = _place_values(config, workflow, *_one_place(found, stage), inputs, last or {})
        values, named, first = place.inputs, place.given, place.data
        flagged, past = _named_data(place), place.past
        wrong += _place_problems(config, workflow, place)
    wrong += _skip_problems(found, skip)
    if wrong:
        raise Refusal(INVALID, wrong[0])
    return Launch(values, named, first, [item["id"] for item, _ in found if item["id"] in skipped], flagged, past)


# Кода гейта в выпуске еще может не быть, а узнать это после работы агента поздно.
def check_code(config: Config, workflow: Owner, skip: Collection[str], stage: str | None = None) -> None:
    """Refuses a run whose gates or actions cannot be executed."""
    changes = section(config.values.tree, workflow.id)
    for place, owner in stages(config, workflow):
        name = place["id"]
        if owner is None or name in skip or (stage is not None and name != stage) or \
                changes.get("stages", {}).get(name, {}).get("enabled") is False:
            continue
        own = changes.get("stages", {}).get(name, {}).get("steps", {})
        for step in steps(owner.data, changes, name):
            if action := _without_code(config, step):
                raise Refusal(UNAVAILABLE, msg("action_no_code", running().dir.name, action))
            given = {**step.get("with", {}), **{name: value for name, value in own.get(step["id"], {}).get("with", {}).items() if value is not None}}
            named = [entry if isinstance(entry, str) else entry["gate"] for entry in step.get("acceptance", [])]
            whole = step.get("uses") == "gate" and "id" not in given
            if "checks" in named or whole:
                here = None if whole or given.get("diff") == "change" else {name, f"{name}.{step['id']}"}
                named += [gate.id for gate in gates.sound(config, config.checks()) if config.checks()[gate.id] != "off" and
                          (here is None or here & set(gate.labels))]
            if step.get("uses") == "gate" and not whole:
                named.append(given["id"])
            for id_ in named:
                gate = gates.find(config, id_)
                if gate and gate.is_python and gate.owner and not (gate.owner.dir / gate.spec["run"]).is_file():
                    raise Refusal(UNAVAILABLE, msg("gate_no_code", running().dir.name, gate.id))


# Ветка задачи встает в клон от базы. Закоммиченный .ah/, которого в базе нет, git из клона уберет, и проекта не станет.
def check_base(config: Config, workflow: Owner, launch: Launch, stage: str | None = None) -> None:
    """Refuses a run whose branch would take .ah/ out of the clone."""
    project, declared = config.project, data.declared(config, workflow)
    name, base_name = data.of_kind(declared, "branch"), data.of_kind(declared, "base")
    chosen = declared[base_name].get("input") if base_name else None   # не объявлен - от какой ветки начнет workflow, не известно
    starts = any(owner and name in owner.data.get("writes", {}) for place, owner in stages(config, workflow) if stage in (None, place["id"]))
    own = apart(workflow.data.get("inputs", {}))
    if not starts or not chosen or (own and launch.inputs.get(own)) or project.workdir != project.root or \
            git.read_at(project.workdir, "HEAD", _CONFIG) is None:
        return
    base = launch.inputs.get(chosen) or git.base_branch(config)
    if git.read_at(project.workdir, f"refs/remotes/origin/{base}", _CONFIG) is not None:
        return
    # Клон может не знать ни самой базы в origin, ни того, что .ah/ в нее уже влили.
    execute([*"git fetch --quiet -- origin".split(), base], cwd=str(project.workdir), timeout=_FETCH)
    # Ветка задачи начинается от первой из ссылок: от базы в origin, а без нее - от локальной.
    found = [git.read_at(project.workdir, ref, _CONFIG) is not None for ref in git.base_refs(project.workdir, base)]
    if found == [False, True]:
        raise Refusal(INVALID, msg("base_not_pushed", base, base))
    if found[:1] == [False]:   # о базе, которой нет вовсе, скажет шаг, который от нее ветвится
        raise Refusal(INVALID, msg("base_no_kit", base, chosen))


def accepted(config: Config, workflow: Owner, place: str | None) -> set[str]:
    """Returns names of the values a call may give to a workflow or to one place."""
    if place is None:
        return set(workflow.data.get("inputs", {}))
    stage = _one_place(list(stages(config, workflow)), place)[1].data
    return {*stage.get("inputs", {}), *(stage.get("reads", {}).keys() & data.declared(config, workflow).keys())}


def check_release() -> None:
    """Refuses a release whose own declarations are unusable."""
    for name in ("events", "hooks"):
        running().declaration(f"engine/{name}.json", f"module#/$defs/{name}")


def place_flags(config: Config, workflow: Owner, place: str, flags: Mapping[str, object]) -> tuple[dict[str, Any], list[str]]:
    """Returns the workflow inputs that the flags of a run of one place stand for and the data they name."""
    found = _place_values(config, workflow, *_one_place(list(stages(config, workflow)), place), flags, {})
    return found.same, _named_data(found)


# Код своего расширения - отдельная программа, его сверяет только вызов.
def has_code(owner: Owner, action: str) -> bool:
    """Tells whether the release has the code of an action of its implementer."""
    name = action.replace("-", "_")
    if isinstance(owner, Extension):
        return owner.custom or hasattr(code.package(owner), name)
    return (owner.code / "actions" / f"{name}.py").is_file()


# Имя этапа значит все его места.
def _named(found: _Places, name: str) -> list[Mapping[str, Any]]:
    """Returns places a name to skip stands for."""
    return [place for place, _ in found if name in (place["id"], stage_of(place))]


def _input_problems(declared: Mapping[str, Any], given: Mapping[str, Any]) -> list[str]:
    found = (input_problem(declared, name, value, f"--{name}") for name, value in given.items())
    return [text for text in found if text]


# Другие места не идут: ни их данные, ни итог не считаются.
def _place_values(config: Config, workflow: Owner, place: Mapping[str, Any], stage: Owner, flags: Mapping[str, object],
                  last: Mapping[str, Any]) -> _Place:
    """Returns the values a run of one place goes with."""
    inputs, reads = stage.data.get("inputs", {}), stage.data.get("reads", {})
    declared = {name: spec for name, spec in data.declared(config, workflow).items() if name in reads}
    types = {name: short_type(spec) for name, spec in inputs.items()} | {name: spec["type"] for name, spec in declared.items()}
    given = typed(types, flags)
    changes = section(config.values.tree, workflow.id).get("stages", {}).get(place["id"], {})
    passed = {**place.get("with", {}), **changes.get("with", {})}
    # Нужный модуль и задачу называет вход workflow, поэтому флаг засчитан входу, который место передает без изменений или который
    # дает данные.
    same = {name: given[key] for key, value in passed.items() if key in given and (name := input_of(value))}
    same |= {spec["input"]: given[name] for name, spec in declared.items() if name in given and "input" in spec}
    run = input_values(config, workflow, same)
    first = {name: run.get(source) for name, source in data.from_inputs(declared, alone=True).items()}
    first |= {name: value for name, value in given.items() if name in declared}
    values: dict[str, Any] = dict(first)   # данные прошлого запуска образцу не засчитываются
    past = [name for name, value in last.items() if name in declared and name not in given and value is not None]
    first |= {name: last[name] for name in past}
    first = {name: value for name, value in first.items() if value not in (None, "")}
    # Задачи у запуска одного места нет: выражение посчитало бы умолчание ее входа, а место приняло бы его за выбор человека.
    tasks = {name for name, spec in workflow.data.get("inputs", {}).items() if isinstance(spec, dict) and spec.get("task")} - same.keys()
    unset = []
    for name, spec in inputs.items():
        value = passed.get(name)
        guessed = input_of(value) is None and any(path.root == "inputs" and path.name in tasks for path in paths(value))
        if name not in given and (guessed or "default" not in spec and (value is None or any(
                path.root in ("stages", "data") or (path.root == "inputs" and run.get(path.name) is None) for path in paths(value)))):
            unset.append(name)
        # Значение выражения посчитает запуск.
        values[name] = spec.get("default") if value is None else run.get(input_of(value) or "") if is_expression(value) else value
    own = {name: value for name, value in given.items() if name not in declared}
    return _Place({**run, **own}, set(own) | set(same), first, stage, unset, past, given, same, values | own)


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


def _named_data(place: _Place) -> list[str]:
    """Returns the data the flags of a run of one place name."""
    return [name for name in place.flags if name in place.stage.data.get("reads", {})]


def _place_problems(config: Config, workflow: Owner, place: _Place) -> Iterator[str]:
    """Names what a run of one place lacks."""
    inputs, reads, declared = place.stage.data.get("inputs", {}), place.stage.data.get("reads", {}), data.declared(config, workflow)
    yield from (msg("input_missing", f"--{name}") for name in place.unset)
    yield from (msg("data_not_given", name) for name, need in reads.items() if need == "required" and name not in place.data)
    yield from _input_problems(inputs, {name: value for name, value in place.flags.items() if name not in reads})
    for name in (name for name in place.flags if name in reads):
        text = problem(place.flags[name], data.hint(workflow, declared[name]), f"--{name}")
        if text:
            yield text
    yield from input_expects(inputs, place.values)
    yield from input_needs(config, workflow, place.same)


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


def _without_code(config: Config, step: Mapping[str, Any]) -> str | None:
    """Returns the action of a step whose code the release does not have."""
    uses = step.get("uses", "")
    name = step.get("with", {}).get("action", "") if uses == "wait" else uses
    module = config.active(name.partition(".")[0])
    action = name.partition(".")[2]
    if module is None or action not in module.actions:
        return None
    owner = module if module.actions[action]["by"] == "module" else calls.provider(config, module, action)
    return None if owner is None or has_code(owner, action) else name
