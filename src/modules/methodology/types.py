"""Contract of the methodology module: the detect action and procedures of the plan and implement steps."""
from typing import Literal, NotRequired, Protocol, TypeAlias, TypedDict

from core.api.types import ActionResult, InitIn, InitOut
from engine.api.types import DetectIn, DetectOut


# Процедура - промпт или фрагмент workflow, ровно одно из двух (extension.schema.json, procedures).
# requires: plan - implement берется, только если план строила та же методология.

class PromptProcedure(TypedDict):
    prompt: str                                  # путь к промпту процедуры в каталоге расширения
    requires: NotRequired[Literal["plan"]]


class StepsProcedure(TypedDict):
    steps: list[dict[str, object]]               # фрагмент workflow вместо промпта, формат шага workflow
    requires: NotRequired[Literal["plan"]]


Procedure: TypeAlias = PromptProcedure | StepsProcedure
"""Procedure of a plan or implement step."""


# процедуры объявляет extension.json (ключ procedures); движок доставляет промпт процедуры в шаг вместе с контрактом шага
# скиллы, скрипты и правила вендора зовет агент по промпту
class Procedures(TypedDict):
    plan: Procedure                   # процедура шага plan, по входному параметру plan
    implement: NotRequired[Procedure] # без нее - implement по умолчанию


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
