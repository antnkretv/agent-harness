from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field, replace
import importlib

MODULES = ("facts_change", "facts_review", "facts_release")
KINDS = ("act", "wait", "pause", "end", "executor")


@dataclass(frozen=True)
class Outcome:

    kind: str
    variant: str = ""
    values: dict = field(default_factory=dict)
    head: str | None = None
    counted: bool | None = None
    poll: bool | None = None
    verdict: str = ""
    reason: str = ""
    tail: str = ""
    edits: str = ""

    def __post_init__(self) -> None:
        if self.kind not in KINDS:
            raise ValueError(self.kind)


def act(variant: str, values: dict | None = None, **fields) -> Outcome:
    return Outcome("act", variant, values or {}, **fields)


def wait(variant: str, values: dict | None = None, **fields) -> Outcome:
    return Outcome("wait", variant, values or {}, **fields)


def pause(variant: str, values: dict | None = None, **fields) -> Outcome:
    return Outcome("pause", variant, values or {}, **fields)


def end(verdict: str, reason: str, **fields) -> Outcome:
    return Outcome("end", verdict=verdict, reason=reason, **fields)


EXECUTOR = Outcome("executor")


@dataclass(frozen=True)
class Fact:
    name: str
    check: Callable | None = None
    variants: dict = field(default_factory=dict)
    delegates: bool = False
    observe: Callable | None = None
    evidence: Callable | None = None
    verdict: Callable | None = None
    settle: Callable | None = None
    prepare: Callable | None = None
    history: bool = False
    first: bool = False
    act: bool = False
    finish: bool = False
    monotonic: bool = False

    @property
    def journaled(self) -> bool:
        return bool(self.observe or self.finish)


@dataclass(frozen=True)
class Action:
    name: str
    run: Callable
    owned: bool = True


REGISTRY: dict[str, Fact] = {}
ACTIONS: dict[str, Action] = {}


def merge(names: tuple[str, ...], **fields) -> None:
    for name in names:
        REGISTRY[name] = replace(REGISTRY.get(name) or Fact(name), **fields)


def checks(*names: str, variants: dict[str, tuple[str, ...]] | None = None, delegates: bool = False):
    def register(function: Callable) -> Callable:
        merge(names, check=function, variants=dict(variants or {}), delegates=delegates)
        return function

    return register


def observes(*names: str, evidence: Callable | bool = False, history: bool = False, first: bool = False,
             act: bool = False):
    def register(function: Callable) -> Callable:
        found = function if evidence is True else evidence or None
        merge(names, observe=function, evidence=found, history=history, first=first, act=act)
        return function

    return register


def judges(*names: str):
    def register(function: Callable) -> Callable:
        merge(names, verdict=function)
        return function

    return register


def settles(*names: str):
    def register(function: Callable) -> Callable:
        merge(names, settle=function, monotonic=True)
        return function

    return register


def prepares(*names: str):
    def register(function: Callable) -> Callable:
        merge(names, prepare=function)
        return function

    return register


def finishes(*names: str) -> None:
    merge(names, finish=True)


def action(name: str, owned: bool = True):
    def register(function: Callable) -> Callable:
        ACTIONS[name] = Action(name, function, owned)
        return function

    return register


def registry() -> dict[str, Fact]:
    for module in MODULES:
        importlib.import_module(module)
    return REGISTRY


def actions() -> dict[str, Action]:
    registry()
    return ACTIONS


def facts(step: dict) -> list[Fact]:
    known = registry()
    return [known[name] for name in step.get("done", []) if name in known]


def checked(step: dict) -> list[Fact]:
    return [fact for fact in facts(step) if fact.check]


def journaled(step: dict) -> list[Fact]:
    return [fact for fact in facts(step) if fact.journaled]
