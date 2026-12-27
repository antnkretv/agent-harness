"""Gate ci-shell: scripts of jobs survive a search without a match."""

import re
from collections.abc import Iterator

from core.api import Finding, GateResult
from core.api.types import GateInput

from ..messages import msg
from .found import changed, finding, result

_KEY = re.compile(r"^\s*(?:before_|after_)?script:\s*(.*)$")
_ITEM = re.compile(r"^(\s*)-\s+(.*)$")
_SEARCH = re.compile(r"(?:^|[|(;&{]\s*)(?:grep|find)\b")
_GUARDED = re.compile(r"\|\|\s*(?:true|:|echo)(?:\s|\)|;|$)")
_FUNCTION = re.compile(r"^(\w+)\(\)\s*\{\s*(.*)$")


def gate(input: GateInput) -> GateResult:
    return result(input["gate"], (finding(input["gate"], text, file, line)
                                  for file, content in changed(input["files"]).items() for line, text in _problems(content)))


def _problems(content: str) -> Iterator[tuple[int, str]]:
    for start, script in _scripts(content.splitlines()):
        if not any(re.match(r"\s*set\s+\+e\b", line) for line in script):
            yield from _searches(start, script)


def _scripts(lines: list[str]) -> Iterator[tuple[int, list[str]]]:
    """Returns commands of jobs with the number of their first line."""
    for index, line in enumerate(lines):
        if key := _KEY.match(line):
            depth = len(line) - len(line.lstrip())
            if key[1] and not re.match(r"[|>#]", key[1]):
                yield index + 1, [key[1]]
            elif key[1][:1] in ("|", ">"):
                yield index + 2, lines[index + 1:_end(lines, index, depth)]
            else:
                yield from _items(lines, index + 1, depth)


def _searches(start: int, script: list[str]) -> Iterator[tuple[int, str]]:
    """Finds substitutions that give the exit code of a search to the script."""
    statements = list(_statements(script))
    risky = _risky([text for _, text in statements])
    for offset, text in statements:
        if "$(" not in text or _GUARDED.search(text):
            continue
        called = next((name for name in risky if re.search(rf"\$\([^)]*\b{name}\b", text)), None)
        if _SEARCH.search(text):
            yield start + offset, msg("gitlab_search")
        elif called:
            yield start + offset, msg("gitlab_search_function", called)


def _end(lines: list[str], index: int, depth: int) -> int:
    """Returns the line after a block that is deeper than its key."""
    return next((number for number, line in enumerate(lines[index + 1:], index + 1)
                 if line.strip() and len(line) - len(line.lstrip()) <= depth), len(lines))


def _items(lines: list[str], first: int, depth: int) -> Iterator[tuple[int, list[str]]]:
    """Returns commands of a list, which may stand at the depth of its key."""
    for index in range(first, len(lines)):
        item = _ITEM.match(lines[index])
        if item and len(item[1]) >= depth:
            block = re.match(r"[|>]", item[2])
            yield (index + 2, lines[index + 1:_end(lines, index, len(item[1]))]) if block else (index + 1, [item[2]])
        elif lines[index].strip() and len(lines[index]) - len(lines[index].lstrip()) <= depth:
            return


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
