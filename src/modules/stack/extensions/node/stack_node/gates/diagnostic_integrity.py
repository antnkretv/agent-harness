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
_FILES = re.compile(r"\bfiles\s*:")
_LEVELS = {"off": 0, "warn": 1, "error": 2, "0": 0, "1": 1, "2": 2}


def gate(input: GateInput) -> GateResult:
    here = set(listed("**")) - marked(input["files"]) - set(context.matching(input["files"], GENERATED))
    return result(input["gate"], (found for path in input["files"] if path in here
                                  for found in _findings(input["gate"], path, input["base"])))


def _findings(gate: str, path: str, base: str) -> Iterator[Finding]:
    if path.endswith(_SOURCES):
        code = _STRING.sub("''", text(path))
        for match in _DIRECTIVE.finditer(code):
            yield finding(gate, msg("node_directive"), path, code.count("\n", 0, match.end()) + 1)
    if path.rpartition("/")[2].startswith("eslint") and path.endswith(SUFFIXES):
        yield from (finding(gate, msg("node_rule_weaker", rule), path) for rule in _weaker(text(path), _before(path, base)))


# Имя без префикса плагина: переименование плагина ослаблением не считается. Область - только "все файлы" или "часть":
# сужение и перенос строк списка файлов правила не ослабляют.
def _weaker(text: str, before: str) -> list[str]:
    """Returns rules with more weak entries than at the base."""
    old, new = _entries(before), _entries(text)
    gained = {(rule, level, everywhere): _total(new, rule, level, everywhere) - _total(old, rule, level, everywhere)
              for rule, _, _ in new for level in _LEVELS.values() for everywhere in (False, True)}
    return sorted({rule for rule, _, _ in new if gained[rule, 0, False] > 0 or gained[rule, 0, True] > 0
                   or gained[rule, 1, False] > 0 > gained[rule, 2, False]})


def _before(path: str, base: str) -> str:
    """Returns the text of a file at the base, nothing for a new file."""
    done = process.run(["git", "show", f"{base}:./{path}"], cwd=str(root()))
    return done["output"] if done["exitCode"] == 0 else ""


def _entries(text: str) -> Counter[tuple[str, int, bool]]:
    """Counts entries of rules by the rule, the level and whether they are for all files."""
    code = _COMMENT.sub(lambda found: found[0] if found[1] else " " * len(found[0]), text)
    return Counter((rule.rpartition("/")[2], _LEVELS[level], not _FILES.search(_object(code, match.start())))
                   for match in _RULE.finditer(code) for rule, level in [match.groups()])


def _total(entries: Counter[tuple[str, int, bool]], rule: str, level: int, everywhere: bool) -> int:
    """Counts entries of a rule with a level, all of them or only the ones for all files."""
    return sum(count for (name, given, whole), count in entries.items() if (name, given) == (rule, level) and whole >= everywhere)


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


def _opening(code: str, position: int) -> int:
    """Returns the brace that opens the object around a position."""
    depth = 0
    for index in range(position - 1, -1, -1):
        depth += (code[index] == "}") - (code[index] == "{")
        if depth < 0:
            return index
    return -1
