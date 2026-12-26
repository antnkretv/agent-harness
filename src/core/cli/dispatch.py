"""Search for a command of any owner, its run, help and refusals."""

import itertools
import os
import signal
import sys
from collections.abc import Callable, Iterable, Mapping, Sequence
from typing import Any

from ..api.cli import Command
from ..api.types import ApiError, ConfigError, SecretMissing, TemplateMissing
from ..config import current
from ..lib.refusal import INVALID, UNAVAILABLE, Refusal
from ..messages import msg
from ..registry import code
from ..registry.calls import acting_as
from ..registry.declarations import Module, Owner, Release, command_file, running
from .output import hide
from .usage import Invocation, parse

_HELP = ("-h", "--help")


# Отказ - одна строка stderr, у команды с silent - ничего.
def main(args: Sequence[str], silent: Callable[[], bool] = lambda: False) -> int:
    """Runs a command and returns its exit code."""
    # Без обработчика отмена завершает только ah, а команда гейта в своей группе работает дальше.
    for name in ("SIGTERM", "SIGHUP", "SIGQUIT"):
        # Сигнал, который запретил nohup, остается запрещенным. SIGHUP и SIGQUIT в Windows нет.
        if hasattr(signal, name) and signal.getsignal(getattr(signal, name)) != signal.SIG_IGN:
            signal.signal(getattr(signal, name), lambda number, _: sys.exit(128 + number))
    try:
        exit_code = _dispatch(args)
        sys.stdout.flush()
        return exit_code
    except BrokenPipeError:
        # Читатель вывода закрылся раньше, например head; иначе Python допишет трассировку при выходе.
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        return 128 + 13  # SIGPIPE, как у других программ: итог команды не дочитан
    except KeyboardInterrupt:
        return 128 + signal.SIGINT
    except Refusal as refusal:
        exit_code, text = refusal.code, str(refusal)
    except (ConfigError, SecretMissing, TemplateMissing) as error:
        exit_code, text = INVALID, str(error)
    except (ApiError, OSError) as error:
        exit_code, text = UNAVAILABLE, str(error)
    if silent():
        return 0
    try:
        text = hide(text)
    except (Refusal, OSError):
        pass  # без проекта или конфига секреты не прочитаны, и в текст отказа они не попали
    print(f"ah: {' '.join(text.split())}", file=sys.stderr)
    return exit_code


def _dispatch(args: Sequence[str]) -> int:
    release = running()
    if not args or args[0] in _HELP:
        return _help(release)
    owner = release.commanded(args[0]) or release.core
    names = {tuple(name.split()): data for name, data in _declared(owner).items()}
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
    return _run(owner, " ".join(name), names[name], args[len(name):])


def _help(release: Release) -> int:
    """Prints all commands by owner."""
    for owner in (*release.parts.values(), *release.modules.values()):
        declarations = _declared(owner)
        if declarations:
            print(f"{owner.data.get('title') or msg('help_module', owner.id)}:")
            _print_usage(declarations.values())
    return 0


# У команды модуля первое слово - его имя.
def _declared(owner: Owner) -> Mapping[str, Any]:
    """Returns command declarations by name."""
    commands: Mapping[str, Any] = owner.data.get("commands", {})
    if not isinstance(owner, Module):
        return commands
    return {f"{owner.id} {name}": {**data, "usage": f"ah {owner.id} {data['usage']}"} for name, data in commands.items()}


def _print_usage(declarations: Iterable[Mapping[str, Any]]) -> None:
    for data in declarations:
        print(f"{data['usage']}\n    {data['description']}")


# Аргументы команды модуля разбирает он сам.
def _run(owner: Owner, name: str, declaration: Mapping[str, Any], args: Sequence[str]) -> int:
    """Runs a command by its file."""
    call: Command | Invocation
    if isinstance(owner, Module):
        # Молчащую команду часто зовут чужие программы: конфиг прочитает первый вызов действия, если до него дойдет.
        if not declaration.get("silent"):
            _check_enabled(owner, declaration["usage"])
        call = Command(declaration["usage"], tuple(args))
    else:
        call = parse(declaration, args)
    try:
        with acting_as(owner.id):
            exit_code: int = code.file(owner, owner.code / command_file(owner.id, name)).run(call)
    except (Refusal, ApiError, OSError):
        raise
    # Без перехвата трассировка дала бы код 1, то есть находки.
    except Exception as error:
        raise Refusal(UNAVAILABLE, msg("owner_no_cli", owner.id, code.failure(error))) from None
    return exit_code


def _check_enabled(module: Module, usage: str) -> None:
    config = current.valid()
    if not module.works_in(config.mode):
        raise Refusal(INVALID, msg("module_wrong_mode", module.id, config.mode))
    if module.id not in config.enabled:
        raise Refusal(INVALID, msg("command_needs_module", usage, module.id, module.id))
