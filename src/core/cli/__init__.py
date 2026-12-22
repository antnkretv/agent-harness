"""Command dispatch of a release: declarations of the core and enabled modules, exit codes and refusals."""

import os
import sys
from collections.abc import Mapping, Sequence
from typing import Any

from ..api.types import ApiError, ConfigError, SecretMissing, TemplateMissing
from ..refusal import INVALID, UNAVAILABLE, Refusal
from ..registry.declarations import Module, Release, running
from . import commands
from .usage import parse, words


def _usage(release: Release) -> int:
    for command in release.commands.values():
        print(f"{command['usage']}\n    {command['description']}")
    for module in release.modules.values():
        for command in module.data.get("commands", {}).values():
            print(f"{command['usage']}\n    {command.get('description', '')}")
    return 0


def _find(release: Release, args: Sequence[str]) -> tuple[Mapping[str, Any], Module | None]:
    """Returns the command declaration and the module that declares it; the longest name wins."""
    declared: list[tuple[Mapping[str, Any], Module | None]] = [(data, None) for data in release.commands.values()]
    declared += [(data, module) for module in release.modules.values()
                 for data in module.data.get("commands", {}).values()]
    found = [item for item in declared if tuple(args[:len(words(item[0]["usage"]))]) == words(item[0]["usage"])]
    if not found:
        raise Refusal(INVALID, f"unknown command {args[0]}. Run: ah --help")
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
    except ApiError as error:
        code, text = UNAVAILABLE, str(error)
    # Хук не мешает агенту: отказ ядра не блокирует его инструменты.
    if args[0] == "hook":
        return 0
    print(f"ah: {' '.join(text.split())}", file=sys.stderr)
    return code
