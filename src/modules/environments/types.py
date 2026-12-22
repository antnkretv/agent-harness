"""Action types and host access extension interface of the environments module."""
from typing import Literal, NotRequired, Protocol, TypeAlias, TypedDict

from core.api.types import ActionResult


# serve (вход EnvRef) - общий код модуля: сервер MCP окружения только на чтение, по одному на окружение; его подключает модуль tools,
# вызывает прокси ah tools mcp serve. telemetry_read зовет observability.query; без observability инструмент отдает error
class EnvRef(TypedDict):
    name: str                         # ключ раздела environments


# Способ деплоя: задание CI проекта или команда. Настройка deploy, "schema": "Deploy".

class JobDeploy(TypedDict):
    job: str                          # задание CI проекта; его запускает шаг run-job workflow deploy


class CommandDeploy(TypedDict):
    run: str                          # команда


Deploy: TypeAlias = JobDeploy | CommandDeploy
"""Deploy method of an environment."""


class Environment(TypedDict):
    name: str
    use: str                          # расширение доступа
    host: str
    deploy: NotRequired[Deploy]
    protection: NotRequired[str]
    url: NotRequired[str]
    server: str                       # имя сервера MCP окружения из capabilities.server расширения


# module.json: "capabilities": "AccessCapabilities"
class AccessCapabilities(TypedDict):
    server: str                       # шаблон имени сервера MCP окружения, ${name} - ключ окружения


class ExecIn(TypedDict):
    name: str
    tool: Literal["repository_read", "stand_status", "workload_logs", "read_result"]
    args: dict[str, str]


class ExecOut(TypedDict):
    output: str                       # хвост вывода; полный текст - в журнале
    exitCode: int


class Access(Protocol):
    """Host access interface of environments.* extensions."""
    def exec(self, i: ExecIn, /) -> ActionResult[ExecOut]: ...
