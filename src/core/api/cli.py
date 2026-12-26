"""Shared functions of a module CLI: arguments, own actions, output and refusals."""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from .types import ActionFailure, ActionSuccess
from ..lib.refusal import INVALID, NOT_CLEAN, UNAVAILABLE, Refusal

# Команду исполняет файл commands/<команда>.py модуля: функция run получает Command, возвращает код выхода.
# Отказ - исключение Refusal(код, текст): ядро печатает его одной строкой в stderr.

__all__ = ["INVALID", "NOT_CLEAN", "UNAVAILABLE", "Command", "Refusal", "finish", "invoke", "parse", "sync", "write"]


@dataclass(frozen=True)
class Command:
    """Called command of a module."""

    usage: str             # строка справки вместе с ah и именем модуля
    args: tuple[str, ...]  # аргументы после имени команды, как их набрали


# модуль со своей формой аргументов разбирает command.args сам
def parse(command: Command) -> dict[str, Any]:
    """Parses the arguments by the usage string into values by name."""
    raise NotImplementedError


# error и pending - отказ: ждать результата команде нечем. Секреты в ответе уже скрыты
def invoke(action: str, input: Mapping[str, Any]) -> ActionSuccess[Any] | ActionFailure:
    """Executes an action of the module whose command is running."""
    raise NotImplementedError


# после правки конфига: команда, которая подключила расширение, сразу раскладывает его файлы
def sync() -> int:
    """Does what ah sync does and returns its exit code."""
    raise NotImplementedError


def write(value: Any) -> None:
    """Prints a text as is and any other value as JSON, secrets are masked."""
    raise NotImplementedError


def finish(result: ActionSuccess[Any] | ActionFailure) -> int:
    """Prints findings or data of an action and returns the exit code."""
    raise NotImplementedError
