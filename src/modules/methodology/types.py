"""Contract of the methodology module: the detect action and procedures that workflow steps wrap."""
from typing import Literal, NotRequired, Protocol, TypedDict

from core.api.types import ActionResult, InitIn, InitOut
from engine.api.types import DetectIn, DetectOut


class Procedure(TypedDict):
    """Procedure of an extension that a workflow step wraps."""
    prompt: str                                  # путь к промпту процедуры в каталоге расширения
    requires: NotRequired[Literal["plan"]]       # берется, только если в запуске пройдена и названная процедура


# процедуры объявляет extension.json (ключ procedures); движок доставляет промпт процедуры в шаг вместе с контрактом шага
# скиллы, скрипты и правила вендора зовет агент по промпту
class Procedures(TypedDict):
    plan: Procedure                    # план задачи
    implement: NotRequired[Procedure]  # код по плану; без нее код пишет агент по контракту шага


# module.json: "capabilities": "MethodologyCapabilities"
class MethodologyCapabilities(TypedDict):
    writes: list[str]                 # маски файлов, которые пишет процесс вендора; проверка doctor local-writes-git


class Methodology(Protocol):
    """Required action of methodology.* extensions."""
    def detect(self, i: DetectIn, /) -> ActionResult[DetectOut]: ...


# у superpowers нет init
class MethodologyInit(Protocol):
    """Optional init action of methodology.* extensions."""
    def init(self, i: InitIn, /) -> ActionResult[InitOut]: ...
