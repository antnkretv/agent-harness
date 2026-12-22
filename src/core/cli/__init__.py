"""Command dispatch of a release: declarations of the core and enabled modules, exit codes and refusals."""

import os
import sys
from collections.abc import Mapping, Sequence
from typing import Any

from ..api.types import ApiError, ConfigError, SecretMissing, TemplateMissing
from ..messages import msg
from ..refusal import INVALID, UNAVAILABLE, Refusal
from ..registry.declarations import Module, Release, running
from . import commands
from .output import hide
from .usage import parse, words


def _declared(release: Release) -> list[tuple[Mapping[str, Any], Module | None]]:
    """Returns command declarations with the modules that declare them; core commands have none."""
    return [*((data, None) for data in release.commands.values()),
            *((data, module) for module in release.modules.values()
              for data in module.data.get("commands", {}).values())]


def _usage(release: Release) -> int:
    for command, _ in _declared(release):
        print(f"{command['usage']}\n    {command.get('description', '')}")
    return 0


def _find(release: Release, args: Sequence[str]) -> tuple[Mapping[str, Any], Module | None]:
    """Returns the command declaration and the module that declares it; the longest name wins."""
    # Хук стартует на каждое событие агента и до запуска обходится без объявлений модулей.
    if args[0] == "hook":
        return release.commands["hook"], None
    found = [item for item in _declared(release)
             if (name := words(item[0]["usage"])) == tuple(args[:len(name)])]
    if not found:
        raise Refusal(INVALID, msg("command_unknown", args[0]))
    return max(found, key=lambda item: len(words(item[0]["usage"])))


def _dispatch(args: Sequence[str]) -> int:
    release = running()
    if not args or args[0] in ("-h", "--help"):
        return _usage(release)
    declaration, module = _find(release, args)
    if "--help" in args or "-h" in args:
        print(declaration["usage"])
        return 0
    invocation = parse(declaration, args)
    if module is not None:
        return commands.module_command(module, declaration, invocation)
    return commands.HANDLERS[" ".join(words(declaration["usage"]))](invocation)


def main(args: Sequence[str]) -> int:
    """Runs a command and returns its exit code; a refusal is one stderr line."""
    try:
        code = _dispatch(args)
        sys.stdout.flush()
        return code
    except BrokenPipeError:
        # Читатель вывода закрылся раньше, например head; иначе Python допишет трассировку при выходе.
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        return 0
    except Refusal as refusal:
        code, text = refusal.code, str(refusal)
    except (ConfigError, SecretMissing, TemplateMissing) as error:
        code, text = INVALID, str(error)
    except (ApiError, OSError) as error:
        code, text = UNAVAILABLE, str(error)
    # Хук не мешает агенту: отказ ядра не блокирует его инструменты.
    if list(args[:1]) == ["hook"]:
        return 0
    try:
        text = hide(text)
    except (Refusal, OSError):
        pass  # без проекта или конфига секреты не прочитаны, и в текст отказа они не попали
    print(f"ah: {' '.join(text.split())}", file=sys.stderr)
    return code
