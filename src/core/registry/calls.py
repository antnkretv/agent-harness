"""Calls of module actions: built-in code in this process, a custom extension as a process with JSON."""

import json
import os
import subprocess
import sys
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any

from ..api.protocol import PROTOCOL
from ..api.types import ActionContext, ActionResult, ApiError, OutOfRunContext
from ..config.effective import Config
from ..journal.mask import mask, mask_json
from ..messages import msg
from ..names import CALLER_ENV
from ..process import TAIL
from ..refusal import Refusal
from . import code
from .declarations import Extension, Module, Owner
from .typecheck import named, problem, short

_caller: ContextVar[str | None] = ContextVar("caller", default=None)


def caller() -> str | None:
    """Returns the module or extension whose code is running."""
    return _caller.get()


@contextmanager
def acting_as(owner: str) -> Iterator[None]:
    """Marks the code inside as code of an owner."""
    token = _caller.set(owner)
    try:
        yield
    finally:
        _caller.reset(token)


def _error(cause: str) -> ActionResult[Any]:
    return {"status": "error", "cause": cause}


def providers(config: Config, module: Module, action: str) -> list[Owner]:
    """Returns who implements an action: the module or its enabled extensions that have it."""
    if module.actions[action]["by"] == "module":
        return [module]
    return [extension for extension in config.of(module.id) if action in extension.actions]


def provider(config: Config, module: Module, action: str) -> Owner | None:
    """Returns who executes a call of an action: its first implementer."""
    return next(iter(providers(config, module, action)), None)


def _context(config: Config, owner: Owner) -> OutOfRunContext:
    return {"root": str(config.project.root), "workdir": str(config.project.workdir), "mode": config.mode,
            "source": "local", "settings": config.settings(owner.id)}


def _environment(config: Config, extension: Extension) -> dict[str, str]:
    """Returns the environment of an extension without secrets of other extensions."""
    foreign: set[str] = set()
    # ah call исполняет чужое действие в дочернем процессе, и его секрет приходит тем же окружением.
    if not extension.data.get("requires"):
        own = {setting.get("env") for setting in extension.settings.values()}
        foreign = {setting["env"] for setting in config.secret_paths().values() if "env" in setting} - own
    return {name: value for name, value in os.environ.items() if name not in foreign} | {CALLER_ENV: extension.id}


def _run_process(config: Config, extension: Extension, request: Mapping[str, Any]) -> Any:
    program = extension.dir / extension.data["run"]
    command = [sys.executable, str(program)] if program.suffix == ".py" else [str(program)]
    try:
        done = subprocess.run(command, input=json.dumps(request).encode(), capture_output=True, check=False,
                              cwd=request["context"]["workdir"], env=_environment(config, extension))
    except OSError as error:
        return _error(msg("extension_not_started", extension.id, error))
    try:
        return json.loads(done.stdout)
    except ValueError:
        tail = mask((done.stderr or done.stdout).decode("utf-8", "replace"), config.secret_values()).strip()[-TAIL:]
        return _error(msg("extension_no_result", extension.id, done.returncode, tail))


def _run_code(owner: Owner, action: str, data: Mapping[str, Any]) -> Any:
    name = action.replace("-", "_")
    try:
        run = getattr(code.package(owner), name) if isinstance(owner, Extension) else \
            code.function(owner, "steps", action, name)
    except (ImportError, OSError, AttributeError) as error:
        return _error(msg("action_no_code", owner.id, action, error))
    return run(data)


def _event_problem(owner: Owner, event: Mapping[str, Any]) -> str | None:
    owners: list[Owner] = [owner, *([owner.module] if isinstance(owner, Extension) else [])]
    prefix, _, name = event["type"].partition("/")
    declared = next((o.data.get("events", {}).get(name) for o in owners if o.id == prefix), None)
    if declared is None:
        return msg("event_undeclared", event["type"])
    module = owner.module.id if isinstance(owner, Extension) else owner.id
    return data_problem(event["data"], declared["data"], module)


def data_problem(data: Any, declared: str | Mapping[str, str], module: str | None) -> str | None:
    """Checks event data against its declaration: a type name or a map of fields to types."""
    if isinstance(declared, str):
        return problem(data, named(declared, module))
    extra = next((name for name in data if name not in declared), None)
    if extra is not None:
        return f"{extra} {msg('key_unknown')}"
    for name, spec in declared.items():
        text = problem(data[name], short(spec, module), name) if name in data else f"{name} {msg('is_required')}"
        if text:
            return text
    return None


def invoke(config: Config, owner: Owner, action: str, data: Mapping[str, Any],
           context: ActionContext | None = None) -> ActionResult[Any]:
    """Executes an action of its implementer and checks both sides against the module types."""
    module = owner.module if isinstance(owner, Extension) else config.enabled[owner.id]
    contract = module.actions[action]
    wrong = problem(data, named(contract["in"], module.id))
    if wrong:
        return _error(msg("action_input", module.id, action, wrong))
    try:
        # Обязательные настройки спрашивает сам init, до его ответа их нет.
        missing = config.missing(owner) if action != "init" else []
        if missing:
            return _error(msg("setting_required", owner.id, missing[0]))
        if isinstance(owner, Extension) and owner.custom:
            request = {"protocol": PROTOCOL, "action": action, "input": data,
                       "context": context or _context(config, owner)}
            result = _run_process(config, owner, request)
        else:
            with acting_as(owner.id):
                result = _run_code(owner, action, data)
    except (ApiError, Refusal) as error:
        return _error(str(error))
    result_type: Any = ActionResult
    wrong = problem(result, result_type[named(contract["out"], module.id)])
    if wrong is None and "events" in result:
        wrong = next(filter(None, (_event_problem(owner, event) for event in result["events"])), None)
    if wrong:
        return _error(msg("action_result_invalid", owner.id, action, wrong))
    checked: ActionResult[Any] = result
    return checked


def call(config: Config, who: str | None, action: str, data: Mapping[str, Any]) -> ActionResult[Any]:
    """Calls an action of another module on behalf of an owner that lists it in requires."""
    name, _, short_action = action.partition(".")
    entry = config.entry(who) if who else None
    owner = entry.extension if entry else config.enabled.get(who or "")
    if owner is None:
        return _error(msg("call_outside_action", action))
    if action not in owner.data.get("requires", []):
        return _error(msg("call_not_required", action, owner.id))
    module = config.active(name)
    if module is None:
        return _error(msg("module_not_enabled", name))
    if short_action not in module.actions:
        return _error(msg("module_no_action", name, short_action))
    implementer = provider(config, module, short_action)
    if implementer is None:
        return _error(msg("action_no_provider", name, short_action))
    result: ActionResult[Any] = mask_json(invoke(config, implementer, short_action, data), config.secret_values())
    return result
