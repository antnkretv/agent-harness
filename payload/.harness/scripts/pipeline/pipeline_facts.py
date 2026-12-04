from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass, field, replace
import importlib
from pathlib import Path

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
    variants: dict | Callable = field(default_factory=dict)
    delegates: bool = False
    action: str = ""
    observe: Callable | None = None
    evidence: Callable | None = None
    verdict: Callable | None = None
    settle: Callable | None = None
    prepare: Callable | None = None
    locate: Callable | None = None
    supply: Callable | None = None
    supplied: tuple[str, ...] = ()
    report: Callable | None = None
    terms: Callable | None = None
    hear: Callable | None = None
    bind: Callable | None = None
    waive: Callable | None = None
    history: bool = False
    first: bool = False
    then: str = ""
    after: str = ""

    @property
    def journaled(self) -> bool:
        return bool(self.observe or self.then or self.after)

    def offered(self, step: dict, steps: list[dict]) -> dict[str, tuple[str, ...]]:
        return self.variants(step, steps) if callable(self.variants) else dict(self.variants)


@dataclass(frozen=True)
class Action:
    name: str
    run: Callable | None = None
    apply: Callable | None = None
    route: Callable | None = None
    owned: bool = True
    flags: tuple[tuple[str, dict], ...] = ()


REGISTRY: dict[str, Fact] = {}
ACTIONS: dict[str, Action] = {}


def declare(*names: str, **fields) -> None:
    for name in names:
        REGISTRY[name] = replace(REGISTRY.get(name) or Fact(name), **fields)


def _hook(names: tuple[str, ...], field_name: str, **fields):
    def register(function: Callable) -> Callable:
        declare(*names, **{field_name: function}, **fields)
        return function

    return register


def checks(*names: str, variants: dict | Callable | None = None, delegates: bool = False, action: str = ""):
    return _hook(names, "check", variants=variants or {}, delegates=delegates, action=action)


def observes(*names: str, evidence: Callable | bool = False, history: bool = False, first: bool = False,
             then: str = ""):
    def register(function: Callable) -> Callable:
        found = function if evidence is True else evidence or None
        declare(*names, observe=function, evidence=found, history=history, first=first, then=then)
        return function

    return register


def judges(*names: str):
    return _hook(names, "verdict")


def settles(*names: str):
    return _hook(names, "settle")


def prepares(*names: str):
    return _hook(names, "prepare")


def locates(*names: str):
    return _hook(names, "locate")


def supplies(name: str, *values: str):
    return _hook((name,), "supply", supplied=values)


def reports(*names: str):
    return _hook(names, "report")


def describes(*names: str):
    return _hook(names, "terms")


def hears(*names: str):
    return _hook(names, "hear")


def binds(*names: str):
    return _hook(names, "bind")


def waives(*names: str):
    return _hook(names, "waive")


def _act(name: str, **fields) -> None:
    ACTIONS[name] = replace(ACTIONS.get(name) or Action(name), **fields)


def action(name: str, owned: bool = True, flags: tuple[tuple[str, dict], ...] = ()):
    def register(function: Callable) -> Callable:
        _act(name, run=function, owned=owned, flags=flags)
        return function

    return register


def applies(name: str):
    def register(function: Callable) -> Callable:
        _act(name, apply=function)
        return function

    return register


def routes(name: str):
    def register(function: Callable) -> Callable:
        _act(name, route=function)
        return function

    return register


def registry() -> dict[str, Fact]:
    for path in sorted(Path(__file__).parent.glob("facts_*.py")):
        importlib.import_module(path.stem)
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


def hooked(steps: Iterable[dict], name: str) -> list[Fact]:
    found: dict[str, Fact] = {}
    for step in steps:
        for fact in facts(step):
            if getattr(fact, name):
                found.setdefault(fact.name, fact)
    return list(found.values())
