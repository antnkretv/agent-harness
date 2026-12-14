from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass, field

KINDS = ("act", "wait", "pause", "end", "executor")


@dataclass(frozen=True)
class Outcome:

    kind: str
    variant: str = ""
    values: dict = field(default_factory=dict)
    head: str | None = None
    poll: bool | None = None
    verdict: str = ""
    reason: str = ""
    tail: str = ""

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
    check: Callable | None = None
    variants: dict | Callable = field(default_factory=dict)
    delegates: bool = False
    action: str = ""
    observe: Callable | None = None
    evidence: Callable | None = None
    report: Callable | None = None
    history: bool = False
    once: bool = False
    first: bool = False
    then: str = ""
    after: str = ""
    done: Callable | None = None

    @property
    def journaled(self) -> bool:
        return bool(self.observe or self.then or self.after)

    def offered(self, step: dict, steps: list[dict]) -> dict[str, tuple[str, ...]]:
        return self.variants(step, steps) if callable(self.variants) else dict(self.variants)


@dataclass(frozen=True)
class Action:
    run: Callable | None = None
    apply: Callable | None = None
    owned: bool = True
    flags: tuple[tuple[str, dict], ...] = ()


def registry() -> dict[str, Fact]:
    import facts_change
    import facts_release
    import facts_review

    return {**facts_change.FACTS, **facts_review.FACTS, **facts_release.FACTS}


def actions() -> dict[str, Action]:
    import facts_change
    import facts_release
    import facts_review

    return {**facts_change.ACTIONS, **facts_review.ACTIONS, **facts_release.ACTIONS}


def facts(step: dict) -> list[Fact]:
    known = registry()
    return [known[name] for name in step.get("done", []) if name in known]


def checked(step: dict) -> list[Fact]:
    return [fact for fact in facts(step) if fact.check]


def journaled(step: dict) -> list[Fact]:
    return [fact for fact in facts(step) if fact.journaled]


def produced(steps: Iterable[dict], name: str) -> bool:
    return any(name in step.get("done", []) for step in steps)


def reported(steps: Iterable[dict]) -> list[Fact]:
    known = registry()
    return [known[name] for name in dict.fromkeys(name for step in steps for name in step.get("done", []))
            if name in known and known[name].report]
