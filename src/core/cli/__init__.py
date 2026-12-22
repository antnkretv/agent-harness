"""Command dispatch of a release: declarations of the core and modules, exit codes and refusals."""

import itertools
import os
import signal
import sys
from collections.abc import Iterable, Mapping, Sequence
from typing import Any

from ..api.cli import Command
from ..api.types import ApiError, ConfigError, SecretMissing, TemplateMissing
from ..messages import msg
from ..refusal import INVALID, UNAVAILABLE, Refusal
from ..registry.declarations import Release, running
from . import commands, modules, workflow
from .output import hide
from .usage import parse

_HELP = ("-h", "--help")
_HANDLERS = {**commands.HANDLERS, **workflow.HANDLERS}


def _print_usage(declarations: Iterable[Mapping[str, Any]]) -> None:
    for data in declarations:
        print(f"{data['usage']}\n    {data['description']}")


def _help(release: Release) -> int:
    """Prints all commands by owner: the core, workflow runs, modules."""
    runs = [data for name, data in release.commands.items() if name in workflow.HANDLERS]
    kit = [data for name, data in release.commands.items() if name not in workflow.HANDLERS]
    sections = [(msg("help_core"), kit), (msg("help_workflow"), runs),
                *((msg("help_module", module.id), list(modules.declared(module).values()))
                  for module in release.modules.values())]
    for title, declarations in sections:
        if declarations:
            print(f"{title}:")
            _print_usage(declarations)
    return 0


def _dispatch(args: Sequence[str]) -> int:
    release = running()
    if not args or args[0] in _HELP:
        return _help(release)
    # Хук стартует на каждое событие агента: команда ядра находится без объявлений модулей.
    module = None if args[0] in release.first_words else release.modules.get(args[0])
    commands_of_owner = modules.declared(module) if module else release.commands
    names = {tuple(name.split()): data for name, data in commands_of_owner.items()}
    name = max((name for name in names if name == tuple(args[:len(name)])), key=len, default=None)
    asks_help = any(arg in _HELP for arg in args)
    if name is None:
        lead = tuple(itertools.takewhile(lambda arg: not arg.startswith("-"), args))
        group = [data for name, data in names.items() if name[:len(lead)] == lead]
        if asks_help and group:
            _print_usage(group)
            return 0
        known = any(name[0] == args[0] for name in names)
        raise Refusal(INVALID, msg("command_unknown", " ".join(lead) or args[0], f"ah {args[0]}" if known else "ah"))
    if asks_help:
        print(names[name]["usage"])
        return 0
    rest = args[len(name):]
    if module:
        return modules.run(module, name[1:], Command(names[name]["usage"], tuple(rest)))
    return _HANDLERS[" ".join(name)](parse(names[name], rest))


def main(args: Sequence[str]) -> int:
    """Runs a command and returns its exit code; a refusal is one stderr line."""
    # Без обработчика отмена завершает только ah, а команда гейта в своей группе работает дальше.
    signal.signal(signal.SIGTERM, lambda number, _: sys.exit(128 + number))
    try:
        code = _dispatch(args)
        sys.stdout.flush()
        return code
    except BrokenPipeError:
        # Читатель вывода закрылся раньше, например head; иначе Python допишет трассировку при выходе.
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        return 0
    except KeyboardInterrupt:
        return 128 + signal.SIGINT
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
