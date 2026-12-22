"""Contract of the tools module: MCP servers and the LSP bridge for agents."""
from typing import Literal, NotRequired, Protocol, TypedDict

from core.api.types import ActionResult, Empty
from engine.api.types import ServersOut


# Серверы дают модули общим действием servers и раздел tools конфига, тип записи - Server.
# Модуль собирает их вызовом core.api.call_each("servers", {}).
class ServerEntry(TypedDict):
    name: str                         # имя сервера
    kind: Literal["mcp", "language"]
    source: str                       # кто объявил: id расширения или config
    agents: list[str]                 # у каких агентов записан
    roles: list[str]                  # разрешенные роли


# место и формат записи в конфиге агента модуль берет из extension.json расширения агента, как для ah sync
class McpAddIn(TypedDict):  # вывод
    name: str                         # имя сервера, lsp - мост LSP


class McpAddOut(TypedDict):
    files: list[str]                  # файлы агентов, куда записан сервер


class McpRemoveIn(TypedDict):
    name: str


class McpRemoveOut(TypedDict):
    files: list[str]                  # файлы агентов, откуда убрана запись


# mcp-list: вход Empty
class McpListOut(TypedDict):
    servers: list[ServerEntry]


# mcp-serve: выход Empty, прокси работает, пока агент держит stdio
class McpServeIn(TypedDict):
    name: str                         # сервер, который проксировать через stdio


# role-servers: общее действие, движок отдает серверы роли расширению агента в режиме headless
class RoleServersIn(TypedDict):
    role: str                         # роль шага


class ServerSource(Protocol):
    """Interface of tools.* extensions."""
    def servers(self, i: Empty, /) -> ActionResult[ServersOut]: ...


class McpCalled(TypedDict):
    server: str                       # имя сервера
    tool: str                         # инструмент MCP
    role: str                         # роль шага
    allowed: bool                     # false - отказ прокси
    reason: NotRequired[str]          # причина отказа: вне запуска или роль не разрешена
