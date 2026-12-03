from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, replace
import importlib

MODULES = ("facts_change", "facts_review", "facts_release")


@dataclass(frozen=True)
class Fact:
    name: str
    check: Callable | None = None
    observe: Callable | None = None
    evidence: Callable | None = None
    history: bool = False
    first: bool = False
    act: bool = False
    finish: bool = False

    @property
    def journaled(self) -> bool:
        return bool(self.observe or self.finish)


REGISTRY: dict[str, Fact] = {}


def merge(names: tuple[str, ...], **fields) -> None:
    for name in names:
        REGISTRY[name] = replace(REGISTRY.get(name) or Fact(name), **fields)


def checks(*names: str):
    def register(function: Callable) -> Callable:
        merge(names, check=function)
        return function

    return register


def observes(*names: str, evidence: Callable | bool = False, history: bool = False, first: bool = False,
             act: bool = False):
    def register(function: Callable) -> Callable:
        found = function if evidence is True else evidence or None
        merge(names, observe=function, evidence=found, history=history, first=first, act=act)
        return function

    return register


def finishes(*names: str) -> None:
    merge(names, finish=True)


def registry() -> dict[str, Fact]:
    for module in MODULES:
        importlib.import_module(module)
    return REGISTRY


def checked(step: dict) -> list[Fact]:
    known = registry()
    return [known[name] for name in step.get("produces", []) if name in known and known[name].check]


def journaled(step: dict) -> list[Fact]:
    known = registry()
    return [known[name] for name in step.get("produces", []) if name in known and known[name].journaled]
