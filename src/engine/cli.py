"""Commands ah workflow <command>."""

from core.cli.output import print_copied, print_parts
from core.cli.usage import Invocation
from core.config import current
from core.context.texts import Part
from core.doctor.required_modules import required_modules
from core.install.eject import copy_of
from core.refusal import INVALID, UNAVAILABLE, Refusal
from core.registry.declarations import Owner, running

from .context import rules
from .doctor.config import input_problem
from .doctor.input_needs import input_needs
from .messages import msg


def _workflow(found: dict[str, Owner], invocation: Invocation) -> Owner:
    """Returns the workflow a command names; an unusable one refuses when its data is read."""
    name = invocation.text("workflow") or ""
    workflow = found.get(name)
    if workflow is None or not workflow.data:
        raise Refusal(INVALID, msg("workflow_unknown", name, ", ".join(found)))
    return workflow


def workflow_run(invocation: Invocation) -> int:
    """Checks what the workflow needs; the release cannot run its steps yet."""
    config = current.valid()
    workflow = _workflow(config.owners, invocation)
    given = dict(invocation.free)
    if issue := invocation.text("issue"):
        given["issue"] = issue
    unfit = (input_problem(workflow, name, value, f"--{name}") for name, value in given.items())
    for problem in (*required_modules(config), *filter(None, unfit), *input_needs(config, workflow, given)):
        raise Refusal(INVALID, problem)
    return _no_engine(invocation)


def _no_engine(invocation: Invocation) -> int:
    release = running()
    for name in ("events", "hooks"):
        release.declaration(f"engine/{name}.json", f"module#/$defs/{name}")
    raise Refusal(UNAVAILABLE, msg("engine_missing", release.dir.name))


workflow_next = workflow_report = workflow_resume = workflow_skip = workflow_cancel = workflow_accept = _no_engine
workflow_requirement_defer = workflow_requirement_drop = workflow_log = _no_engine


def workflow_show(invocation: Invocation) -> int:
    """Prints a workflow and its file."""
    config = current.valid()
    file = _workflow(config.owners, invocation).dir / "workflow.yaml"
    print_parts(config, [Part(file, file.read_text(encoding="utf-8"))])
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
