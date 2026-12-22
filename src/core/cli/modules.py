"""Commands of modules: declared in module.json, run by cli.py of the module."""

from collections.abc import Mapping, Sequence
from typing import Any

from ..api.cli import Command
from ..config import current
from ..messages import msg
from ..refusal import INVALID, UNAVAILABLE, Refusal
from ..registry import code
from ..registry.calls import acting_as
from ..registry.declarations import Module


def declared(module: Module) -> Mapping[str, Any]:
    """Returns command declarations by name; the module name becomes the first word of a command."""
    return {f"{module.id} {name}": {**data, "usage": f"ah {module.id} {data['usage']}"}
            for name, data in module.data.get("commands", {}).items()}


def run(module: Module, name: Sequence[str], command: Command) -> int:
    """Runs a command by the function of cli.py that has its name; the function parses the arguments."""
    config = current.valid()
    if module.id not in config.enabled:
        raise Refusal(INVALID, msg("command_needs_module", command.usage, module.id, module.id))
    if not module.works_in(config.mode):
        raise Refusal(INVALID, msg("module_wrong_mode", module.id, config.mode))
    try:
        handler = getattr(code.file(module, module.code / "cli.py"), "_".join(name).replace("-", "_"))
    # Сбой загрузки бывает любым исключением кода модуля, а ломает он только команды этого модуля.
    except Exception as error:
        raise Refusal(UNAVAILABLE, msg("module_no_cli", module.id, error)) from None
    with acting_as(module.id):
        exit_code: int = handler(command)
    return exit_code
