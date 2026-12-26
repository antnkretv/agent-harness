"""Gate ci-shell: scripts of workflows survive a search without a match and take no text of a stranger."""

import itertools
import re
from collections.abc import Iterator

from core.api import GateResult
from core.api.types import GateInput

from ..messages import msg
from .found import changed, finding, result

_RUN = re.compile(r"^(\s*(?:-\s+)?)run:\s*(.*)$")
_CUSTOM_SHELL = re.compile(r"^\s*(?:-\s+)?shell:\s*(?!.*-\w*e).*\{0\}")   # без -e поиск задание не роняет
_SEARCH = re.compile(r"(?:^|[|(;&{]\s*)(?:grep|find)\b")
_GUARDED = re.compile(r"\|\|\s*(?:true|:|echo)(?:\s|\)|;|$)")
_FUNCTION = re.compile(r"^(\w+)\(\)\s*\{\s*(.*)$")
_UNTRUSTED = re.compile(
    r"\$\{\{[^}]*?\b(github\.(?:head_ref|event\.(?:(?:issue|pull_request|discussion)\.(?:title|body)|(?:comment|review)\.body|"
    r"pull_request\.head\.(?:ref|label|repo\.default_branch)|workflow_run\.(?:head_branch|display_title)|"
    r"(?:head_commit|commits[^}]*?)\.(?:message|author\.\w+))))\b")


def gate(input: GateInput) -> GateResult:
    return result(input["gate"], (finding(input["gate"], text, file, line)
                                  for file, content in changed(input["files"]).items() for line, text in _problems(content)))


def _problems(content: str) -> Iterator[tuple[int, str]]:
    lines = content.splitlines()
    for run, start, script in _scripts(lines):
        for number, line in enumerate(script, start):
            yield from ((number, msg("github_untrusted", found[1])) for found in _UNTRUSTED.finditer(line))
        if _lenient(lines, run) or any(re.match(r"\s*set\s+\+e\b", line) for line in script):
            continue
        yield from _searches(start, script)


def _scripts(lines: list[str]) -> Iterator[tuple[int, int, list[str]]]:
    """Returns scripts of steps with the index of their key and the number of their first line."""
    for index, line in enumerate(lines):
        run = _RUN.match(line)
        if run and run[2] and not re.match(r"[|>]", run[2]):
            yield index, index + 1, [run[2]]
        elif run and run[2]:
            end = next((number for number, inner in enumerate(lines[index + 1:], index + 1)
                        if inner.strip() and len(inner) - len(inner.lstrip()) <= len(run[1])), len(lines))
            yield index, index + 2, lines[index + 1:end]


# Оболочку задает шаг, затем defaults задания, затем defaults файла. Ключи шага стоят на глубине его run.
def _lenient(lines: list[str], run: int) -> bool:
    """Tells whether the shell of a step goes on after an error."""
    depth = len(lines[run]) - len(lines[run].lstrip(" -"))
    found = [line for line in _block(lines, run, depth) if re.match(rf"[ -]{{{depth}}}shell:", line)]
    steps = next((line for line in reversed(lines[:run]) if re.match(r"\s*steps:", line)), "")
    for level in (len(steps) - len(steps.lstrip()), 0):
        around = _block(lines, run, level)
        start = next((number for number, line in enumerate(around) if re.match(rf" {{{level}}}defaults:", line)), None)
        if start is not None:
            inner = itertools.takewhile(lambda line: not line.strip() or len(line) - len(line.lstrip()) > level, around[start + 1:])
            found += [line for line in inner if re.match(r"\s+shell:", line)]
    return bool(found and _CUSTOM_SHELL.match(found[0]))


def _searches(start: int, script: list[str]) -> Iterator[tuple[int, str]]:
    """Finds substitutions that give the exit code of a search to the script."""
    statements = list(_statements(script))
    risky = _risky([text for _, text in statements])
    for offset, text in statements:
        if "$(" not in text or _GUARDED.search(text):
            continue
        called = next((name for name in risky if re.search(rf"\$\([^)]*\b{name}\b", text)), None)
        if _SEARCH.search(text):
            yield start + offset, msg("github_search")
        elif called:
            yield start + offset, msg("github_search_function", called)


# Шаг начинает дефис, он левее ключей.
def _block(lines: list[str], inside: int, depth: int) -> list[str]:
    """Returns the lines around one that are at least as deep, a step starts at its dash."""
    first = inside
    while first and not re.match(rf" {{{max(depth - 2, 0)}}}- ", lines[first]) and (
            not lines[first - 1].strip() or len(lines[first - 1]) - len(lines[first - 1].lstrip(" -")) >= depth):
        first -= 1
    last = inside + 1
    while last < len(lines) and (not lines[last].strip() or len(lines[last]) - len(lines[last].lstrip()) >= depth):
        last += 1
    return lines[first:last]


def _statements(script: list[str]) -> Iterator[tuple[int, str]]:
    """Joins lines of a command that goes on."""
    first, text = 0, ""
    for offset, line in enumerate(script):
        first = first if text else offset
        text = f"{text} {line.strip()}".strip()
        if text.endswith("\\") or text.count("$(") > text.count(")"):
            text = text.rstrip("\\").strip()
            continue
        yield first, text
        text = ""


def _risky(statements: list[str]) -> list[str]:
    """Returns functions whose last command is a search."""
    found, name, last = [], "", ""
    for text in statements:
        if opened := _FUNCTION.match(text):
            name, last = opened[1], opened[2]
        closed = text.rstrip(";").endswith("}")
        last = last if opened else last if text == "}" else text
        if name and closed:
            if _SEARCH.search(last.rstrip("}; ")) and not _GUARDED.search(last):
                found.append(name)
            name = ""
    return found
