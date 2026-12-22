"""Commands of parts and modules: declared next to their owner, run by its cli.py."""

from collections.abc import Mapping, Sequence
from typing import Any

from ..api.cli import Command
from ..api.types import ApiError
from ..config import current
from ..messages import msg
from ..refusal import INVALID, UNAVAILABLE, Refusal
from ..registry import code
from ..registry.calls import acting_as
from ..registry.declarations import Module, Owner
from .usage import Invocation, parse


def declared(owner: Owner) -> Mapping[str, Any]:
    """Returns command declarations by name; the module name becomes the first word of a command."""
    commands: Mapping[str, Any] = owner.data.get("commands", {})
    if not isinstance(owner, Module):
        return commands
    return {f"{owner.id} {name}": {**data, "usage": f"ah {owner.id} {data['usage']}"} for name, data in commands.items()}


def _check_enabled(module: Module, usage: str) -> None:
    config = current.valid()
    if not module.works_in(config.mode):
        raise Refusal(INVALID, msg("module_wrong_mode", module.id, config.mode))
    if module.id not in config.enabled:
        raise Refusal(INVALID, msg("command_needs_module", usage, module.id, module.id))


def run(owner: Owner, name: Sequence[str], declaration: Mapping[str, Any], args: Sequence[str]) -> int:
    """Runs a command by the function of cli.py that has its name; a module parses the arguments itself."""
    call: Command | Invocation
    if isinstance(owner, Module):
        # Молчащая команда идет на каждое событие агента: конфиг прочитает первый вызов действия, если до него дойдет.
        if not declaration.get("silent"):
            _check_enabled(owner, declaration["usage"])
        name, call = name[1:], Command(declaration["usage"], tuple(args))
    else:
        call = parse(declaration, args)
    try:
        with acting_as(owner.id):
            handler = getattr(code.file(owner, owner.code / "cli.py"), "_".join(name).replace("-", "_"))
            exit_code: int = handler(call)
    except (Refusal, ApiError, OSError):
        raise
    # Без перехвата трассировка дала бы код 1, то есть находки.
    except Exception as error:
        raise Refusal(UNAVAILABLE, msg("owner_no_cli", owner.id, code.failure(error))) from None
    return exit_code
