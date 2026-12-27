"""Contract of the issue-dev workflow: data of its stages, test kinds and their scenarios."""

from typing import Literal, NotRequired, TypeAlias, TypedDict, final

from core.api.types import Finding


class ChangeText(TypedDict):
    title: str                                      # заголовок PR по шаблону git commit-title
    slots: dict[str, str]                           # слоты шаблона git/change-body


class ReviewFinding(Finding):
    thread: NotRequired[str]                        # id треда PR, есть у замечания круга в CI


# Запись настройки tests: ключ - имя вида для --tests, вариант задает поле run или agent.


@final
class RunKind(TypedDict):
    run: str                                        # команда, идет тем же механизмом, что гейт
    format: Literal["junit", "sarif", "exit-code"]  # формат ее вывода
    env: NotRequired[str]                           # ключ раздела environments; вход environment сильнее, адрес стенда приходит переменной окружения AH_URL


class Scenarios(TypedDict):
    scenarios: str                                  # каталог в проекте или внешний источник со схемой URL
    tools: NotRequired[list[str]]                   # записи раздела tools, которые получает роль tester


@final
class AgentKind(TypedDict):
    agent: Scenarios                                # сценарии проходит роль tester
    env: NotRequired[str]                           # как у RunKind


TestKind: TypeAlias = RunKind | AgentKind
"""Test kind of the tests setting."""


# файл <id>.yaml в каталоге сценариев
class Scenario(TypedDict):
    name: str                                       # название
    steps: list[str]                                # шаги, хотя бы один
    expected: str | list[str]                       # ожидаемый результат
