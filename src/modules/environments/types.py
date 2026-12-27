"""Action types and host access extension interface of the environments module."""
from typing import Literal, NotRequired, Protocol, TypeAlias, TypedDict

from core.api.types import ActionResult


# Команда serve <name> - сервер MCP окружения только на чтение, по одному на окружение; имена отдает действие servers,
# запускает прокси сервера. telemetry_read зовет observability.query; без observability инструмент отдает error
class EnvRef(TypedDict):
    name: str                         # ключ раздела environments


# Способ деплоя: задание CI проекта или команда. Настройка deploy, "schema": "Deploy".

class JobDeploy(TypedDict):
    job: str                          # задание CI проекта


class CommandDeploy(TypedDict):
    run: str                          # команда


Deploy: TypeAlias = JobDeploy | CommandDeploy
"""Deploy method of an environment."""

# Что ставят: ветку задачи, предвыпуск, выпуск или прежнюю версию.
DeployMode = Literal["change", "prerelease", "release", "rollback"]


# describe с mode и deploy: режима нет в настройке modes или поле deploy не задано - failure.
class DescribeIn(EnvRef):
    mode: NotRequired[DeployMode]     # что собираются ставить; нет - окружение не проверяется
    ref: NotRequired[str]             # ветка или тег для ${Slug}


# ${Slug} в url и revision - имя ветки или тега, годное для адреса: строчные латинские буквы, цифры и дефисы, до 63 знаков.
class Environment(TypedDict):
    name: str
    use: str                          # расширение доступа
    deploy: NotRequired[Deploy]
    modes: list[str]
    protection: NotRequired[str]
    url: str                          # адрес стенда, пусто - не задан
    server: NotRequired[str]          # имя сервера MCP окружения из capabilities.server расширения


# Задание CI: cicd.run-job со входами mode, version, sha и slug, ответ - сразу после запуска.
# Команда: переменные окружения AH_MODE, AH_VERSION, AH_REF, AH_SHA и AH_SLUG, ответ - после конца, код не 0 - failure.
# Повтор запускает деплой снова, даже если коммит уже стоит: прошлый деплой мог упасть после его смены.
# Одновременные деплои одного окружения исключает задание или команда проекта.
class DeployIn(EnvRef):
    mode: DeployMode
    ref: str                          # ветка или тег на origin
    sha: NotRequired[str]             # нет - коммит ref
    version: NotRequired[str]         # у change нет


class DeployOut(TypedDict):
    job: NotRequired[str]             # id задания CI, у команды нет
    url: str                          # адрес стенда, пусто - не задан


# Задание упало - failure с его адресом. Команда revision напечатала другой коммит - pending.
class GetDeployIn(EnvRef):
    ref: str
    sha: NotRequired[str]             # нет - коммит ref
    job: NotRequired[str]             # нет - сверяется только revision; не задана и она - success
    wait: NotRequired[int]            # срок ожидания итога, секунды; к сроку итога нет - error


class GetDeployOut(TypedDict):
    state: Literal["success", "pending"]


# module.json: "capabilities": "AccessCapabilities"
class AccessCapabilities(TypedDict):
    server: NotRequired[str]          # шаблон имени сервера MCP окружения, ${name} - ключ окружения


class ExecIn(TypedDict):
    name: str
    tool: Literal["repository_read", "stand_status", "workload_logs", "read_result"]
    args: dict[str, str]


class ExecOut(TypedDict):
    output: str                       # первая часть вывода, продолжение дает read_result
    exitCode: int


class Access(Protocol):
    """Host access interface of environments.* extensions."""
    def exec(self, i: ExecIn, /) -> ActionResult[ExecOut]: ...
