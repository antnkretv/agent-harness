"""Contract of the tools module: MCP servers and the LSP bridge for agents."""
from typing import Literal, NotRequired, TypeAlias, TypedDict


# Серверы объявляют расширения (ключ servers описания) и раздел tools конфига; вариант задает kind.
# Действий by: extension у модуля нет, поэтому Protocol расширения нет.

class _ServerBase(TypedDict):
    run: str                          # команда запуска
    env: NotRequired[list[str]]       # переменные окружения с секретами сервера
    roles: NotRequired[list[str]]     # роли, которым сервер разрешен


class McpServer(_ServerBase):
    kind: Literal["mcp"]              # сервер MCP


class LspServer(_ServerBase):
    kind: Literal["lsp"]              # языковой сервер для моста LSP
    paths: list[str]                  # маски файлов


Server: TypeAlias = McpServer | LspServer
"""MCP server or language server."""


class ServerEntry(TypedDict):
    name: str                         # имя сервера
    kind: Literal["mcp", "lsp"]
    source: str                       # кто объявил: id расширения или config
    agents: list[str]                 # у каких агентов записан
    roles: list[str]                  # разрешенные роли


# место и формат записи в конфиге агента ядро берет из extension.json расширения агента, как для ah sync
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


# servers: серверы роли передает агенту режим headless
class ServersIn(TypedDict):
    role: str                         # роль шага


class ServersOut(TypedDict):
    servers: dict[str, Server]        # разрешенные роли серверы


class McpCalled(TypedDict):
    server: str                       # имя сервера
    tool: str                         # инструмент MCP
    role: str                         # роль шага
    allowed: bool                     # false - отказ прокси
    reason: NotRequired[str]          # причина отказа: вне запуска или роль не разрешена
