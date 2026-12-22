"""Action types and stack extension interface of the stack module."""
from typing import Literal, NotRequired, Protocol, TypedDict

from core.api.types import ActionResult, InitIn, InitOut


class App(TypedDict):
    dir: str                          # каталог приложения от корня репозитория
    use: str                          # расширение стека без модуля
    entry: NotRequired[str]           # файл, по которому расширение нашло приложение


class FindAppsIn(TypedDict):
    root: str


class FindAppsOut(TypedDict):
    apps: list[App]


class PrepareIn(TypedDict):
    app: App
    ci: bool                          # True - задание CI, False - облачная сессия


class PrepareOut(TypedDict):
    steps: list[str]                  # что сделано: SDK, инструменты, зависимости


class FactsIn(TypedDict):
    app: App


class Facts(TypedDict):
    comment: list[str]                # регулярные выражения комментария
    testFile: list[str]               # маски тестовых файлов
    suppression: list[str]            # регулярные выражения подавления диагностики
    generated: list[str]              # маски порожденных файлов


# форма записи - запись kind: lsp раздела tools; модули друг друга не импортируют, поэтому тип свой
class LanguageServer(TypedDict):
    kind: Literal["lsp"]
    run: str                          # команда запуска
    paths: list[str]                  # маски файлов


# module.json: "capabilities": "StackCapabilities"
class StackCapabilities(TypedDict):
    servers: dict[str, LanguageServer]   # языковые серверы, их отдает действие servers


# servers: общее действие, его зовет модуль, который ведет серверы агента
class ServersOut(TypedDict):
    servers: dict[str, LanguageServer]   # языковой сервер по имени


class Stack(Protocol):
    """Interface of stack.* extensions."""
    # корневой workspace с пакетами - не приложение, корень - приложение только без пакетов
    def find_apps(self, i: FindAppsIn, /) -> ActionResult[FindAppsOut]: ...
    def init(self, i: InitIn, /) -> ActionResult[InitOut]: ...            # записи checks; команды долгих тестов - находка
    def prepare(self, i: PrepareIn, /) -> ActionResult[PrepareOut]: ...
    def facts(self, i: FactsIn, /) -> ActionResult[Facts]: ...
