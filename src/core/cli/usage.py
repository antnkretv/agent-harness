"""Command line parser driven by the usage string of a command declaration."""

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from ..lib.refusal import INVALID, Refusal
from ..messages import msg

_SHORT = re.compile(r"-[a-z](?:=|$)")
_TOKEN = re.compile(r"\[[^\]]+\](?:\.\.\.)?|--[a-z-]+ <[^>]+>|\S+")


@dataclass
class _Option:
    takes_value: bool
    required: bool
    repeat: bool
    values: list[str] | None


@dataclass
class _Syntax:
    positionals: list[tuple[str, bool]] = field(default_factory=list)  # имя, обязателен
    options: dict[str, _Option] = field(default_factory=dict)
    choices: list[list[str]] = field(default_factory=list)             # [--a | --b]: не больше одного из них
    wildcard: bool = False  # --<name> <value>: имя ключа задает объявление владельца


# free - параметры, имена которых usage не называет, короткие - одной буквой; без значения - True.
@dataclass
class Invocation:
    """Parsed arguments by name without dashes."""

    values: dict[str, Any] = field(default_factory=dict)
    free: list[tuple[str, str | bool]] = field(default_factory=list)

    def text(self, name: str) -> str | None:
        """Returns an argument."""
        value = self.values.get(name)
        return None if value is None else str(value)

    def flag(self, name: str) -> bool:
        """Tells whether an option without a value is given."""
        return bool(self.values.get(name))

    def number(self, name: str, least: int) -> int | None:
        """Returns an argument as an integer not below the least one."""
        value = self.text(name)
        if value is None:
            return None
        if not (value.isascii() and value.isdigit() and int(value) >= least):
            raise Refusal(INVALID, msg("option_not_number", name, least))
        return int(value)


def parse(declaration: Mapping[str, Any], args: Sequence[str]) -> Invocation:
    """Parses the arguments after the command name."""
    syntax = _syntax(declaration)
    result = Invocation()
    metadata: Mapping[str, Any] = declaration.get("args", {})
    rest, positionals = list(args), list(syntax.positionals)

    def refuse(problem: str) -> Refusal:
        return Refusal(INVALID, msg("usage", problem, declaration["usage"]))

    def check(name: str, value: str, allowed: Sequence[str] | None) -> None:
        if allowed and value not in allowed:
            raise refuse(f"{name} {msg('must_be_one_of', ', '.join(allowed))}")

    while rest:
        arg = rest.pop(0)
        short = syntax.wildcard and _SHORT.match(arg)
        if not arg.startswith("--") and not short:
            if not positionals:
                raise refuse(msg("argument_unexpected", arg))
            name = positionals.pop(0)[0]
            check(name, arg, metadata.get(name, {}).get("values"))
            result.values[name] = arg
            continue
        name, has_value, value = arg[1 if short else 2:].partition("=")
        option = syntax.options.get(name)
        if option is None and not (syntax.wildcard and name):
            raise refuse(msg("option_unknown", name))
        if option is not None and not option.takes_value:
            if has_value:
                raise refuse(msg("option_no_value", name))
            result.values[name] = True
            continue
        if not has_value:
            if option is None and (not rest or rest[0].startswith("--") or _SHORT.match(rest[0])):
                result.free.append((name, True))
                continue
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
    for names in syntax.choices:
        given = [f"--{name}" for name in names if name in result.values]
        if len(given) > 1:
            raise refuse(msg("options_exclude", *given[:2]))
    missing = [f"<{name}>" for name, required in positionals if required]
    missing += [f"--{name}" for name, option in syntax.options.items() if option.required and name not in result.values]
    if missing:
        raise refuse(f"{missing[0]} {msg('is_required')}")
    return result


def _syntax(declaration: Mapping[str, Any]) -> _Syntax:
    usage: str = declaration["usage"]
    args: Mapping[str, Any] = declaration.get("args", {})
    syntax = _Syntax()
    command = re.split(r" (?:<|\[|--)", usage)[0]
    for token in _TOKEN.findall(usage.removeprefix(command)):
        optional, repeat = token.startswith("["), token.endswith("...")
        forms = token.removesuffix("...").strip("[]").split(" | ")
        if len(forms) > 1:
            syntax.choices.append([form.partition(" ")[0].removeprefix("--") for form in forms])
        for form in forms:
            name, _, value = form.partition(" ")
            if name.startswith("--<"):
                syntax.wildcard = True
            elif name.startswith("--"):
                literal = [value] if value and not value.startswith("<") else None
                syntax.options[name[2:]] = _Option(bool(value), not optional, repeat,
                                                   args.get(name, {}).get("values") or literal)
            else:
                # <a>[.<b>] - один аргумент, имя ему дает первая часть.
                syntax.positionals.append((re.split("[<>]", name)[1], not optional))
    return syntax
