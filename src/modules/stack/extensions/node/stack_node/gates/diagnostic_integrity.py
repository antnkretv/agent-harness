"""Gate stack.node/diagnostic-integrity: a change does not switch diagnostics off."""

import re
from collections import Counter
from collections.abc import Iterator

from core.api import Finding, GateResult, context, process
from core.api.types import GateInput

from ..messages import msg
from ..repo.files import GENERATED, SUFFIXES, listed, marked, root, text
from .result import finding, result

_SOURCES = (*SUFFIXES, ".astro", ".vue", ".svelte")
_DIRECTIVE = re.compile(r"(?://|/\*+|<!--|^\s*\*)\s*(?:eslint-disable(?:-next-line|-line)?\b|@ts-(?:ignore|nocheck|expect-error)\b)"
                        r"|/\*+\s*eslint(?=\s)", re.MULTILINE)
_STRING = re.compile(r"""(["'`])(?:\\.|(?!\1)[^\\\n])*\1""")
_COMMENT = re.compile(r"""(["'`])(?:\\.|(?!\1).)*\1|//[^\n]*|/\*.*?\*/""", re.DOTALL)
_RULE = re.compile(r"""["']([@\w/-]+)["']\s*:\s*(?:\[\s*)?["']?(off|warn|error|0|1|2)["']?(?=[\s,\]}])""")
_FILES = re.compile(r"\bfiles\s*:\s*(\[[^\]]*\]|[^,}\n]+)")
_LEVELS = {"off": 0, "warn": 1, "error": 2, "0": 0, "1": 1, "2": 2}


def gate(input: GateInput) -> GateResult:
    here = set(listed("**"))
    return result(input["gate"], (found for path in input["files"] if path in here
                                  for found in _findings(input["gate"], path, input["base"])))


def _findings(gate: str, path: str, base: str) -> Iterator[Finding]:
    if path.endswith(_SOURCES):
        code = _STRING.sub("''", text(path))
        lines = [code.count("\n", 0, match.end()) + 1 for match in _DIRECTIVE.finditer(code)]
        if lines and not context.matching([path], GENERATED) and not marked(path, base):
            yield from (finding(gate, msg("node_directive"), path, line) for line in lines)
    if path.rpartition("/")[2].startswith("eslint") and path.endswith(SUFFIXES):
        yield from (finding(gate, msg("node_rule_weaker", rule), path) for rule in _weaker(text(path), _before(path, base)))


# Имя без префикса плагина: переименование плагина ослаблением не считается.
def _weaker(text: str, before: str) -> list[str]:
    """Returns rules that are off for more files or a warning instead of an error."""
    old, new = _entries(before), _entries(text)
    were, are = (Counter((rule, level) for rule, level, _ in entries) for entries in (old, new))
    weaker = {rule for rule, level, masks in new if level == 0
              and not _covered(masks, [known for name, given, known in old if (name, given) == (rule, 0)])}
    weaker |= {rule for rule, _ in are if are[rule, 1] > were[rule, 1] and are[rule, 2] < were[rule, 2]}
    return sorted(weaker)


def _before(path: str, base: str) -> str:
    """Returns the text of a file at the base, nothing for a new file."""
    done = process.run(["git", "show", f"{base}:./{path}"], cwd=str(root()))
    return done["output"] if done["exitCode"] == 0 else ""


def _entries(text: str) -> list[tuple[str, int, list[str]]]:
    """Returns the rule, the level and the file masks of each entry, no masks for all files."""
    code = _COMMENT.sub(lambda found: found[0] if found[1] else " " * len(found[0]), text)
    return [(rule.rpartition("/")[2], _LEVELS[level], _masks(_object(code, match.start())))
            for match in _RULE.finditer(code) for rule, level in [match.groups()]]


def _covered(masks: list[str], known: list[list[str]]) -> bool:
    """Tells whether a rule was already off for the files of the masks."""
    if any(not item for item in known):
        return True
    return bool(masks) and all(any(_inside(mask, old) for item in known for old in item) for mask in masks)


# Список из переменной сравнивается как текст.
def _masks(block: str) -> list[str]:
    """Returns file masks of a config object."""
    return [mask for value in _FILES.findall(block) for mask in re.findall(r"""["'`]([^"'`]+)["'`]""", value) or [value.strip()]]


def _object(code: str, position: int) -> str:
    """Returns the config object around a rule."""
    start = _opening(code, _opening(code, position))
    if start < 0:
        return ""
    depth, end = 0, start
    for end in range(start, len(code)):
        depth += (code[end] == "{") - (code[end] == "}")
        if depth == 0:
            break
    return code[start:end]


def _inside(mask: str, old: str) -> bool:
    """Tells whether a mask is the old one or names a part of its directory."""
    directory, deep, rest = old.partition("**")
    return mask == old or bool(deep) and mask.startswith(directory) and (rest in ("", "/*") or mask.endswith(rest))


def _opening(code: str, position: int) -> int:
    """Returns the brace that opens the object around a position."""
    depth = 0
    for index in range(position - 1, -1, -1):
        depth += (code[index] == "}") - (code[index] == "{")
        if depth < 0:
            return index
    return -1
