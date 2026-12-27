"""Action types and stack extension interface of the stack module."""
from typing import Any, NotRequired, Protocol, TypedDict

from core.api.types import ActionResult, InitIn, InitOut


class App(TypedDict):
    dir: str                          # каталог приложения от корня репозитория; path занят каталогом своего расширения
    use: str                          # расширение стека без модуля
    entry: NotRequired[str]           # файл, по которому расширение нашло приложение


class FindAppsIn(TypedDict):
    root: str


class FindAppsOut(TypedDict):
    apps: list[App]


class PrepareIn(TypedDict):
    app: App
    ci: bool                          # False - зависимости можно ставить без сверки с lock-файлом


class PrepareOut(TypedDict):
    steps: list[str]                  # что сделано: SDK, инструменты, зависимости


class FactsIn(TypedDict):
    app: App


class Facts(TypedDict):
    comment: list[str]                # регулярные выражения комментария
    testFile: list[str]               # маски тестовых файлов
    suppression: list[str]            # регулярные выражения подавления диагностики
    generated: list[str]              # маски порожденных файлов


# module.json: "capabilities": "StackCapabilities"
class StackCapabilities(TypedDict):
    servers: NotRequired[dict[str, Any]]  # языковые серверы по имени, их отдает действие servers; форму сверяет тот, кто их собирает


class Stack(Protocol):
    """Interface of stack.* extensions."""
    # корневой workspace с пакетами - не приложение, корень - приложение только без пакетов
    def find_apps(self, i: FindAppsIn, /) -> ActionResult[FindAppsOut]: ...
    def init(self, i: InitIn, /) -> ActionResult[InitOut]: ...            # записи checks; команды долгих тестов - находка
    def prepare(self, i: PrepareIn, /) -> ActionResult[PrepareOut]: ...
    def facts(self, i: FactsIn, /) -> ActionResult[Facts]: ...
