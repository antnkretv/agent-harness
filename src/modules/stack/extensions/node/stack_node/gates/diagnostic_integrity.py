"""Gate stack.node/diagnostic-integrity: a change does not switch diagnostics off."""

import re
from collections import Counter
from collections.abc import Iterator

from core.api import Finding, GateResult, process
from core.api.types import GateInput

from ..messages import msg
from ..repo.files import listed, root, text
from .result import finding, result

_SOURCES = (".ts", ".tsx", ".mts", ".cts", ".js", ".jsx", ".mjs", ".cjs", ".astro", ".vue", ".svelte")
_DIRECTIVE = re.compile(r"(?://|/\*+|<!--|^\s*\*)\s*(?:eslint-disable(?:-next-line|-line)?\b|@ts-(?:ignore|nocheck|expect-error)\b)"
                        r"|/\*+\s*eslint\s")
_STRING = re.compile(r"""(["'`])(?:\\.|(?!\1)[^\\\n])*\1""")
_COMMENT = re.compile(r"""(["'`])(?:\\.|(?!\1).)*\1|//[^\n]*|/\*.*?\*/""", re.DOTALL)
_RULE = re.compile(r"""["']([@\w/-]+)["']\s*:\s*(?:\[\s*)?["']?(off|warn|error|0|1|2)["']?(?=[\s,\]}])""")
_SCOPE = re.compile(r"\b(?:files|ignores)\s*:\s*\[[^\]]*\]")
_LEVELS = {"off": 0, "warn": 1, "error": 2}


def gate(input: GateInput) -> GateResult:
    here = set(listed("**"))
    return result(input["gate"], (found for path in input["files"] if path in here
                                  for found in _findings(input["gate"], path, input["base"])))


def _findings(gate: str, path: str, base: str) -> Iterator[Finding]:
    if path.endswith(_SOURCES):
        for number, line in enumerate(text(path).splitlines(), 1):
            if _DIRECTIVE.search(_STRING.sub("''", line)):
                yield finding(gate, msg("node_directive"), path, number)
    if path.rpartition("/")[2].startswith("eslint.config."):
        yield from (finding(gate, msg("node_rule_weaker", rule), path) for rule in _weaker(text(path), _before(path, base)))


# Правило без префикса плагина: переименование плагина ослаблением не считается.
def _weaker(text: str, before: str) -> list[str]:
    """Returns rules with more weak entries than at the base."""
    old, new = _entries(before), _entries(text)
    weaker = {rule for (rule, scope, level), count in new.items() if level == 0 and count > old[rule, scope, level]}
    for rule in {rule for rule, _, _ in new}:
        warned, strict = (sum(count for (name, _, level), count in found.items() if name == rule and level == wanted) - sum(
            count for (name, _, level), count in other.items() if name == rule and level == wanted)
            for found, other, wanted in ((new, old, 1), (old, new, 2)))
        if warned > 0 and strict > 0:
            weaker.add(rule)
    return sorted(weaker)


def _before(path: str, base: str) -> str:
    """Returns the text of a file at the base, nothing for a new file."""
    done = process.run(["git", "show", f"{base}:./{path}"], cwd=str(root()))
    return done["output"] if done["exitCode"] == 0 else ""


def _entries(text: str) -> Counter[tuple[str, str, int]]:
    """Counts entries of rules by the rule, the files of its config object and the level."""
    code = _COMMENT.sub(lambda found: found[0] if found[1] else " " * len(found[0]), text)
    return Counter((rule.rpartition("/")[2], _scope(code, match.start()), _LEVELS[level] if level in _LEVELS else int(level))
                   for match in _RULE.finditer(code) for rule, level in [match.groups()])


def _scope(code: str, position: int) -> str:
    """Returns files and ignores of the config object around a rule."""
    start = _opening(code, _opening(code, position))
    depth, end = 0, start
    for end in range(max(start, 0), len(code)):
        depth += (code[end] == "{") - (code[end] == "}")
        if depth == 0:
            break
    return " ".join(_SCOPE.findall(code[max(start, 0):end])) if start >= 0 else ""


def _opening(code: str, position: int) -> int:
    """Returns the brace that opens the object around a position."""
    depth = 0
    for index in range(position - 1, -1, -1):
        depth += (code[index] == "}") - (code[index] == "{")
        if depth < 0:
            return index
    return -1
