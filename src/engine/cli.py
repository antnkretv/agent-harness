"""Commands ah workflow <command>."""

from collections.abc import Iterator, Mapping, Sequence
from typing import Any

from core.cli.output import print_copied, print_parts
from core.cli.usage import Invocation
from core.config import current
from core.context.texts import Part
from core.install.checks import required_modules
from core.install.eject import copy_of
from core.refusal import INVALID, UNAVAILABLE, Refusal
from core.registry.declarations import Owner, running

from .checks import problems
from .context import rules
from .expressions import input_of, paths
from .inputs import input_expects, input_needs, input_problem, typed
from .messages import msg
from .places import Way, section, stage_of, stages, ways, workflows

_Places = Sequence[tuple[Mapping[str, Any], Owner | None]]


def _workflow(found: dict[str, Owner], invocation: Invocation) -> Owner:
    """Returns the workflow a command names; reading its data refuses an unusable one."""
    known = workflows(found)
    name = invocation.text("workflow") or ""
    if name not in known:
        raise Refusal(INVALID, msg("workflow_unknown", name, ", ".join(known)))
    known[name].data
    return known[name]


def _one_place(found: _Places, name: str, changes: Mapping[str, Any]) -> tuple[Mapping[str, Any], Mapping[str, Any]]:
    """Returns the inputs a run of one place takes and the values the workflow gives them."""
    if not name:
        raise Refusal(INVALID, msg("name_empty", "--stage"))
    place, stage = next((item for item in found if item[0]["id"] == name), (None, None))
    if place is None:
        raise Refusal(INVALID, msg("place_none", "--stage", name, ", ".join(item["id"] for item, _ in found)))
    if stage is None:
        raise Refusal(INVALID, f"--stage {name}: {msg('stage_unknown', stage_of(place))}")
    return stage.data.get("inputs", {}), {**place.get("with", {}), **changes.get(name, {}).get("with", {})}


def _missing(inputs: Mapping[str, Any], values: Mapping[str, Any], given: Mapping[str, Any]) -> Iterator[str]:
    """Names required inputs of one place without a value: other places do not run, so what they give does not count."""
    for name, spec in inputs.items():
        alone = values.get(name) is not None and all(path.root != "stages" for path in paths(values[name]))
        if name not in given and "default" not in spec and not alone:
            yield msg("input_missing", f"--{name}")


def _flag_problems(inputs: Mapping[str, Any], given: Mapping[str, Any]) -> list[str]:
    found = (input_problem(inputs, name, value, f"--{name}") for name, value in given.items())
    return [text for text in found if text]


def _skip_problems(found: _Places, names: str) -> Iterator[str]:
    """Names places --skip may not turn off; a stage name means every place of the stage."""
    for name in names.split(","):
        if not name:
            yield msg("name_empty", "--skip")
            continue
        named = [place for place, _ in found if name in (place["id"], stage_of(place))]
        if not named:
            yield msg("place_none", "--skip", name, ", ".join(place["id"] for place, _ in found))
        yield from (msg("place_required", f"--skip {name}", place["id"]) for place in named if not place.get("optional"))


def workflow_run(invocation: Invocation) -> int:
    """Checks what the run needs; the release cannot run its steps yet."""
    config = current.valid()
    workflow = _workflow(config.owners, invocation)
    flags = dict(invocation.free)
    if issue := invocation.text("issue"):
        flags["issue"] = issue
    found = list(stages(config, workflow))
    wrong = [*required_modules(config), *problems(config, workflow)]
    for _, stage in found:
        if stage:
            stage.data
    place, skip = invocation.text("stage"), invocation.text("skip")
    if place is None:
        inputs = workflow.data.get("inputs", {})
        given = typed(inputs, flags)
        wrong += [*_flag_problems(inputs, given), *input_expects(config, workflow, given), *input_needs(config, workflow, given)]
    else:
        inputs, passed = _one_place(found, place, section(config.values.tree, workflow.id).get("stages", {}))
        given = typed(inputs, flags)
        # Нужный модуль называет вход workflow, поэтому флаг этапа засчитан входу, который место передает без изменений.
        same = {name: given[key] for key, value in passed.items() if key in given and (name := input_of(value))}
        wrong += [*_missing(inputs, passed, given), *_flag_problems(inputs, given), *input_needs(config, workflow, same)]
    wrong += _skip_problems(found, skip) if skip is not None else []
    if wrong:
        raise Refusal(INVALID, wrong[0])
    return _no_engine(invocation)


def _no_engine(invocation: Invocation) -> int:
    release = running()
    for name in ("events", "hooks"):
        release.declaration(f"engine/{name}.json", f"module#/$defs/{name}")
    raise Refusal(UNAVAILABLE, msg("engine_missing", release.dir.name))


workflow_next = workflow_report = workflow_resume = workflow_skip = workflow_cancel = workflow_accept = _no_engine
workflow_requirement_defer = workflow_requirement_drop = workflow_log = _no_engine


def _line(way: Way, marks: Sequence[str] = ()) -> str:
    """Returns a place or a step with its marks and the transitions other than to the next line."""
    marks = [*marks, *([msg("place_next", " | ".join(dict.fromkeys(way.next)))] if way.next else []),
             *([msg("place_failure", way.on_failure)] if way.on_failure else [])]
    stage = stage_of(way.item)
    return " ".join(["-", way.item["id"], *([f"({stage})"] if stage != way.item["id"] else []),
                     *([f"[{', '.join(marks)}]"] if marks else [])])


def workflow_show(invocation: Invocation) -> int:
    """Prints places in the order of the run with the steps the project inserts into, then the files."""
    config = current.valid()
    workflow = _workflow(config.owners, invocation)
    changes = section(config.values.tree, workflow.id)
    files = [workflow.dir / "workflow.yaml"]
    for way, (place, stage) in zip(ways(workflow.data["stages"], changes), stages(config, workflow), strict=True):
        change = changes.get("stages", {}).get(place["id"], {})
        marks = [msg("place_optional")] if place.get("optional") else []
        marks += [msg("place_off")] if change.get("enabled") is False else []
        print(_line(way, marks))
        if stage and change.keys() & {"before", "after"}:
            for step in ways(stage.data["steps"], change):
                print(f"  {_line(step)}")
        files += [stage.dir / "stage.yaml"] if stage else []
    print_parts(config, [Part(file, file.read_text(encoding="utf-8")) for file in dict.fromkeys(files)])
    return 0


def workflow_rules(invocation: Invocation) -> int:
    """Prints rules and overrides of the registry."""
    registry = rules.read(current.valid())
    if registry is None:
        raise Refusal(INVALID, msg("rules_no_registry"))
    for entry in registry.get("rules", []):
        roles = f" roles: {', '.join(entry['roles'])}" if "roles" in entry else ""
        print(f"{entry['id']} {entry['path']} {', '.join(entry['paths'])}{roles}")
    for override in registry.get("overrides", []):
        print(f"{override['id']} override {override['status']}")
    return 0


def workflow_eject(invocation: Invocation) -> int:
    """Copies a workflow of the release into .ah/."""
    config = current.valid()
    workflow = _workflow(config.registry.built_in, invocation)
    own = config.owners[workflow.id].dir   # копию в папке другого написания повторить нельзя
    target = config.project.ah / "workflows" / workflow.id if own == workflow.dir else own
    copy = copy_of(config, "workflow", workflow.dir, target)
    print_copied(config, copy)
    return 0
