"""Command line parser driven by the usage string of a command declaration."""

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from ..messages import msg
from ..refusal import INVALID, Refusal

_TOKEN = re.compile(r"\[[^\]]+\](?:\.\.\.)?|--[a-z-]+ <[^>]+>|\S+")


@dataclass
class _Option:
    takes_value: bool
    required: bool
    repeat: bool
    values: list[str] | None


@dataclass
class _Syntax:
    words: tuple[str, ...]
    positionals: list[tuple[str, bool]] = field(default_factory=list)  # имя, обязателен
    options: dict[str, _Option] = field(default_factory=dict)
    wildcard: bool = False  # --<input> <value>: имя ключа задает workflow


@dataclass
class Invocation:
    """Parsed arguments by name without dashes; free holds options whose names the workflow declares."""

    values: dict[str, Any] = field(default_factory=dict)
    free: list[tuple[str, str]] = field(default_factory=list)

    def text(self, name: str) -> str | None:
        """Returns the argument; None when it is not given."""
        value = self.values.get(name)
        return None if value is None else str(value)

    def flag(self, name: str) -> bool:
        """Tells whether an option without a value is given."""
        return bool(self.values.get(name))


def words(usage: str) -> tuple[str, ...]:
    """Returns the words that name the command, without ah."""
    return tuple(re.findall(r"[^\s<\[-][^\s<\[]*", re.split(r" (?:<|\[|--)", usage)[0]))[1:]


def _syntax(declaration: Mapping[str, Any]) -> _Syntax:
    usage: str = declaration["usage"]
    args: Mapping[str, Any] = declaration.get("args", {})
    syntax = _Syntax(words(usage))
    for token in _TOKEN.findall(usage)[len(syntax.words) + 1:]:
        optional, repeat = token.startswith("["), token.endswith("...")
        for form in token.removesuffix("...").strip("[]").split(" | "):
            name, _, value = form.partition(" ")
            if name == "--<input>":
                syntax.wildcard = True
            elif name.startswith("--"):
                literal = [value] if value and not value.startswith("<") else None
                syntax.options[name[2:]] = _Option(bool(value), not optional, repeat,
                                                   args.get(name, {}).get("values") or literal)
            else:
                syntax.positionals.append((re.sub(r"[<>]", "", name), not optional))
    return syntax


def parse(declaration: Mapping[str, Any], args: Sequence[str]) -> Invocation:
    """Parses the arguments after ah, the command words included; a mismatch is an invalid invocation."""
    syntax = _syntax(declaration)
    result = Invocation()
    metadata: Mapping[str, Any] = declaration.get("args", {})
    rest, positionals = list(args[len(syntax.words):]), list(syntax.positionals)

    def refuse(problem: str) -> Refusal:
        return Refusal(INVALID, msg("usage", problem, declaration["usage"]))

    def check(name: str, value: str, allowed: Sequence[str] | None) -> None:
        if allowed and value not in allowed:
            raise refuse(f"{name} {msg('must_be_one_of', ', '.join(allowed))}")

    while rest:
        arg = rest.pop(0)
        if not arg.startswith("--"):
            if not positionals:
                raise refuse(msg("argument_unexpected", arg))
            name = positionals.pop(0)[0]
            check(name, arg, metadata.get(name, {}).get("values"))
            result.values[name] = arg
            continue
        name, has_value, value = arg[2:].partition("=")
        option = syntax.options.get(name)
        if option is None and not (syntax.wildcard and name):
            raise refuse(msg("option_unknown", name))
        if option is not None and not option.takes_value:
            if has_value:
                raise refuse(msg("option_no_value", name))
            result.values[name] = True
            continue
        if not has_value:
            if not rest:
                raise refuse(msg("option_needs_value", name))
            value = rest.pop(0)
        if option is None:
            result.free.append((name, value))
            continue
        check(f"--{name}", value, option.values)
        if option.repeat:
            result.values.setdefault(name, []).append(value)
        elif name in result.values:
            raise refuse(msg("option_twice", name))
        else:
            result.values[name] = value
    missing = [f"<{name}>" for name, required in positionals if required]
    missing += [f"--{name}" for name, option in syntax.options.items() if option.required and name not in result.values]
    if missing:
        raise refuse(f"{missing[0]} {msg('is_required')}")
    return result
