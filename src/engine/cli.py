"""Commands ah workflow <command>."""

import re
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
from .inputs import input_needs, input_problem
from .messages import msg
from .places import section, stage_of, stages, workflows

_Places = Sequence[tuple[Mapping[str, Any], Owner | None]]

# Обязательный вход, который дает только прошлое место: при одном месте его берут из флага.
_FROM_PLACE = re.compile(r"\$\{\{\s*\.stages\.[\w.-]+\s*\}\}")


def _workflow(found: dict[str, Owner], invocation: Invocation) -> Owner:
    """Returns the workflow a command names; reading its data refuses an unusable one."""
    known = workflows(found)
    name = invocation.text("workflow") or ""
    if name not in known:
        raise Refusal(INVALID, msg("workflow_unknown", name, ", ".join(known)))
    known[name].data
    return known[name]


def _one_place(found: _Places, name: str, given: Mapping[str, Any],
               changes: Mapping[str, Any]) -> tuple[Mapping[str, Any], list[str]]:
    """Returns the inputs a run of one place takes and the ones it has no value for."""
    place, stage = next((item for item in found if item[0]["id"] == name), (None, None))
    if place is None or stage is None:
        raise Refusal(INVALID, msg("place_none", "--stage", name, ", ".join(item["id"] for item, _ in found)))
    inputs: Mapping[str, Any] = stage.data.get("inputs", {})
    values = {**place.get("with", {}), **changes.get("stages", {}).get(name, {}).get("with", {})}
    missing = [msg("input_missing", f"--{key}") for key, spec in inputs.items() if key not in given
               and "default" not in spec and (key not in values or _FROM_PLACE.fullmatch(str(values[key])))]
    return inputs, missing


def _skip_problems(found: _Places, names: str) -> Iterator[str]:
    """Names places --skip may not turn off; a stage name means every place of the stage."""
    for name in names.split(","):
        named = [place for place, _ in found if name in (place["id"], stage_of(place))]
        if not named:
            yield msg("place_none", "--skip", name, ", ".join(place["id"] for place, _ in found))
        yield from (msg("place_required", f"--skip {name}", place["id"]) for place in named if not place.get("optional"))


def workflow_run(invocation: Invocation) -> int:
    """Checks what the run needs; the release cannot run its steps yet."""
    config = current.valid()
    workflow = _workflow(config.owners, invocation)
    given = dict(invocation.free)
    if issue := invocation.text("issue"):
        given["issue"] = issue
    found = list(stages(config, workflow))
    wrong = [*required_modules(config), *problems(config, workflow)]
    for _, stage in found:
        if stage:
            stage.data
    inputs = workflow.data.get("inputs", {})
    if place := invocation.text("stage"):
        inputs, missing = _one_place(found, place, given, section(config.values.tree, workflow.id))
        wrong += missing
    wrong += filter(None, (input_problem(inputs, name, value, f"--{name}") for name, value in given.items()))
    wrong += _skip_problems(found, invocation.text("skip") or "") if invocation.text("skip") else []
    wrong += input_needs(config, workflow, {} if place else given)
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


def workflow_show(invocation: Invocation) -> int:
    """Prints the order of places, then the file of the workflow and of each stage in it."""
    config = current.valid()
    workflow = _workflow(config.owners, invocation)
    changes = section(config.values.tree, workflow.id).get("stages", {})
    files = [workflow.dir / "workflow.yaml"]
    for place, stage in stages(config, workflow):
        marks = [msg("place_optional")] if place.get("optional") else []
        marks += [msg("place_off")] if changes.get(place["id"], {}).get("enabled") is False else []
        print(" ".join(["-", place["id"], *([f"({stage_of(place)})"] if stage_of(place) != place["id"] else []),
                        *([f"[{', '.join(marks)}]"] if marks else [])]))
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
    copy = copy_of(config, "workflow", workflow.dir, config.project.ah / "workflows" / workflow.id)
    print_copied(config, copy)
    return 0
