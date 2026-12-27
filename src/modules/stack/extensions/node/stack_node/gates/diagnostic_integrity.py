"""Gate stack.node/diagnostic-integrity: a change does not switch diagnostics off."""

import re
from collections import Counter
from collections.abc import Iterator

from core.api import Finding, GateResult, process
from core.api.types import GateInput

from ..messages import msg
from ..repo.files import SUFFIXES, listed, root, text
from .result import finding, result

_SOURCES = (*SUFFIXES, ".astro", ".vue", ".svelte")
_DIRECTIVE = re.compile(r"(?://|/\*+|<!--|^\s*\*)\s*(?:eslint-disable(?:-next-line|-line)?\b|@ts-(?:ignore|nocheck|expect-error)\b)"
                        r"|/\*+\s*eslint(?=\s)", re.MULTILINE)
_STRING = re.compile(r"""(["'`])(?:\\.|(?!\1)[^\\\n])*\1""")
_COMMENT = re.compile(r"""(["'`])(?:\\.|(?!\1).)*\1|//[^\n]*|/\*.*?\*/""", re.DOTALL)
_RULE = re.compile(r"""["']([@\w/-]+)["']\s*:\s*(?:\[\s*)?["']?(off|warn|error|0|1|2)["']?(?=[\s,\]}])""")
_SCOPE = re.compile(r"\b(?:files|ignores)\s*:\s*\[[^\]]*\]")
_LEVELS = {"off": 0, "warn": 1, "error": 2, "0": 0, "1": 1, "2": 2}


def gate(input: GateInput) -> GateResult:
    here = set(listed("**"))
    return result(input["gate"], (found for path in input["files"] if path in here
                                  for found in _findings(input["gate"], path, input["base"])))


def _findings(gate: str, path: str, base: str) -> Iterator[Finding]:
    if path.endswith(_SOURCES):
        code = _STRING.sub("''", text(path))
        for match in _DIRECTIVE.finditer(code):
            yield finding(gate, msg("node_directive"), path, code.count("\n", 0, match.end()) + 1)
    if path.rpartition("/")[2].startswith("eslint") and path.endswith(SUFFIXES):
        yield from (finding(gate, msg("node_rule_weaker", rule), path) for rule in _weaker(text(path), _before(path, base)))


# Правило без префикса плагина: переименование плагина ослаблением не считается.
def _weaker(text: str, before: str) -> list[str]:
    """Returns rules with more weak entries than at the base."""
    old, new = _entries(before), _entries(text)
    weaker = {rule for (rule, scope, level), count in new.items() if level == 0 and count > old[rule, scope, level]}
    weaker |= {rule for rule, _, _ in new
               if _total(new, rule, 1) > _total(old, rule, 1) and _total(new, rule, 2) < _total(old, rule, 2)}
    return sorted(weaker)


def _before(path: str, base: str) -> str:
    """Returns the text of a file at the base, nothing for a new file."""
    done = process.run(["git", "show", f"{base}:./{path}"], cwd=str(root()))
    return done["output"] if done["exitCode"] == 0 else ""


def _entries(text: str) -> Counter[tuple[str, str, int]]:
    """Counts entries of rules by the rule, the files of its config object and the level."""
    code = _COMMENT.sub(lambda found: found[0] if found[1] else " " * len(found[0]), text)
    return Counter((rule.rpartition("/")[2], _scope(code, match.start()), _LEVELS[level])
                   for match in _RULE.finditer(code) for rule, level in [match.groups()])


def _total(entries: Counter[tuple[str, str, int]], rule: str, level: int) -> int:
    """Counts entries of a rule with a level."""
    return sum(count for (name, _, given), count in entries.items() if (name, given) == (rule, level))


def _scope(code: str, position: int) -> str:
    """Returns files and ignores of the config object around a rule."""
    start = _opening(code, _opening(code, position))
    if start < 0:
        return ""
    depth, end = 0, start
    for end in range(start, len(code)):
        depth += (code[end] == "{") - (code[end] == "}")
        if depth == 0:
            break
    return " ".join(_SCOPE.findall(code[start:end]))


def _opening(code: str, position: int) -> int:
    """Returns the brace that opens the object around a position."""
    depth = 0
    for index in range(position - 1, -1, -1):
        depth += (code[index] == "}") - (code[index] == "{")
        if depth < 0:
            return index
    return -1
