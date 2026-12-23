"""Shared functions of a module CLI: arguments, own actions, output and refusals."""

import json
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from .types import ActionFailure, ActionResult, ActionSuccess
from ..messages import msg
from ..refusal import INVALID, NOT_CLEAN, UNAVAILABLE, Refusal

# Команду исполняет файл cli/<команда>.py модуля: функция run получает Command, возвращает код выхода.
# Отказ - исключение Refusal(код, текст): ядро печатает его одной строкой в stderr.

__all__ = ["INVALID", "NOT_CLEAN", "UNAVAILABLE", "Command", "Refusal", "finish", "invoke", "parse", "sync", "write"]


@dataclass(frozen=True)
class Command:
    """Called command of a module."""

    usage: str             # строка справки вместе с ah и именем модуля
    args: tuple[str, ...]  # аргументы после имени команды, как их набрали


# модуль со своей формой аргументов разбирает command.args сам
def parse(command: Command) -> dict[str, Any]:
    """Parses the arguments by the usage string into values by name; a mismatch is a refusal."""
    from ..cli.console import usage

    return usage.parse({"usage": command.usage}, command.args).values


# error и pending - отказ: ждать результата команде нечем. Секреты в ответе уже скрыты
def invoke(action: str, input: Mapping[str, Any]) -> ActionSuccess[Any] | ActionFailure:
    """Executes an action of the module whose command is running."""
    from ..config import current
    from ..journal.mask import mask_json
    from ..registry import calls

    config = current.valid()
    module = config.enabled.get(calls.caller() or "")
    if module is None:
        raise Refusal(UNAVAILABLE, msg("call_outside_action", action))
    if action not in module.actions:
        raise Refusal(UNAVAILABLE, msg("module_no_action", module.id, action))
    owner = calls.provider(config, module, action)
    if owner is None:
        raise Refusal(INVALID, msg("action_no_provider", module.id, action))
    result: ActionResult[Any] = mask_json(calls.invoke(config, owner, action, input), config.secret_values())
    if result["status"] == "error":
        raise Refusal(UNAVAILABLE, result["cause"])
    if result["status"] == "pending":
        raise Refusal(UNAVAILABLE, msg("action_no_result", module.id, action, result["status"]))
    return result


# после правки конфига: команда, которая подключила расширение, сразу раскладывает его файлы
def sync() -> int:
    """Does what ah sync does and returns its exit code."""
    from ..cli.console.output import print_findings, warn
    from ..config import current
    from ..install.sync import sync

    return print_findings(sync(current.valid(), warn))


def write(value: Any) -> None:
    """Prints a text as is and any other value as JSON, secrets are masked."""
    from ..cli.console.output import hide

    shown = hide(value)
    print(shown if isinstance(shown, str) else json.dumps(shown, ensure_ascii=False))


def finish(result: ActionSuccess[Any] | ActionFailure) -> int:
    """Prints findings or data of an action and returns the exit code."""
    from ..cli.console.output import print_findings

    if result["status"] == "failure":
        print_findings(result["findings"])
        return NOT_CLEAN
    if result["data"]:
        write(result["data"])
    return 0
