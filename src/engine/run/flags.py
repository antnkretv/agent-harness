"""Flags of a run in a message and in the arguments of a call."""

import re
import uuid
from collections.abc import Mapping
from typing import Any

from core.config.effective import Config
from core.lib.refusal import INVALID, Refusal

from ..api.types import InputsSource
from ..definition.inputs import input_problem, short_flags, short_type, typed
from ..definition.places import find_workflow, workflow_named
from ..journal.machine import Message, told
from ..messages import msg
from .service import Call

_SKILL = r"\s*{}ah-([a-z0-9][a-z0-9-]*)(?=\s|$)"
_FLAG = re.compile(r"""\s+(?:--(?P<name>[a-z][a-z0-9-]*)|-(?P<letter>[a-z])(?=[=\s]|$))(?:(?:=|\s+(?!--|-[a-z](?:[=\s]|$)))(?:"(?P<double>[^"]*)"|'(?P<single>[^']*)'|(?P<plain>\S+)))?""")


# Флаги стоят сразу за скиллом, дальше идет свободный текст.
def read(config: Config, text: str, source: InputsSource, prefix: str) -> tuple[str, Message] | None:
    """Returns the workflow and the flags of a message that starts with the skill of a workflow."""
    skill = re.match(_SKILL.format(re.escape(prefix)), text)
    workflow = find_workflow(config.owners, skill[1]) if skill else None
    if skill is None or workflow is None:
        return None
    declared, at = workflow.data.get("inputs", {}), skill.end()
    letters = short_flags(declared)
    given: dict[str, Any] = {}
    while found := _FLAG.match(text, at):
        form, at = "name" if found["name"] else "letter", found.end()
        name = letters.get(found[form], found[form])
        value = next((found[quote] for quote in ("double", "single", "plain") if found[quote] is not None), None)
        if value is None or (_is_flag(declared, name) and value not in ("true", "false")):
            value, at = True, found.end(form)
        given[name] = value
    stage, skip = given.pop("stage", None), given.pop("skip", None)
    if True in (stage, skip):
        raise Refusal(INVALID, msg("message_no_value", "--stage" if stage is True else "--skip"))
    if stage is None:
        _check(declared, given)
    return workflow.id, {"id": str(uuid.uuid4()), "flags": given, "stage": stage, "skip": None if skip is None else skip.split(","), "source": source}


# Аргумент сильнее сообщения. Сообщение о другой задаче или другом месте остается ждать своего вызова.
def merged(config: Config, workflow: str, flags: Mapping[str, object], stage: str | None, skip: list[str] | None) -> tuple[Call, Message | None]:
    """Returns the call with the flags of the message and the message when the call takes it."""
    message = told(str(config.project.workdir), workflow)
    sources: dict[str, InputsSource] = dict.fromkeys((*flags, "stage", "skip"), "shell")
    declared = workflow_named(config.owners, workflow).data.get("inputs", {})
    if message is None or _elsewhere(message, declared, flags, stage):
        return Call(flags, sources, stage=stage, skip=skip), None
    all_flags = {**message["flags"], **flags}
    sources |= {name: message["source"] for name, value in message["flags"].items() if str(all_flags[name]) == str(value)}
    if stage in (None, message["stage"]) and message["stage"] is not None:
        stage, sources["stage"] = message["stage"], message["source"]
    if skip in (None, message["skip"]) and message["skip"] is not None:
        skip, sources["skip"] = message["skip"], message["source"]
    return Call(all_flags, sources, stage=stage, skip=skip), message


def _is_flag(declared: Mapping[str, Any], name: str) -> bool:
    return name in declared and short_type(declared[name]) == "bool"


def _check(declared: Mapping[str, Any], given: Mapping[str, Any]) -> None:
    """Refuses flags the workflow does not take."""
    values = typed({name: short_type(spec) for name, spec in declared.items()}, given)
    wrong = next(filter(None, (input_problem(declared, name, value, f"--{name}") for name, value in values.items())), None)
    if wrong:
        raise Refusal(INVALID, wrong)


def _elsewhere(message: Message, declared: Mapping[str, Any], flags: Mapping[str, object], stage: str | None) -> bool:
    if stage is not None and message["stage"] != stage:
        return True
    tasks = [name for name, spec in declared.items() if isinstance(spec, dict) and spec.get("task")]
    return any(name in flags and str(message["flags"].get(name, flags[name])) != str(flags[name]) for name in tasks)
