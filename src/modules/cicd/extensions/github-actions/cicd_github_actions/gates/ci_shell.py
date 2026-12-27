"""Gate ci-shell: scripts of workflows survive a search without a match and take no text of a stranger."""

import re
from collections.abc import Iterator

from core.api import Finding, GateResult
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
    for start, script in _scripts(lines):
        for number, line in enumerate(script, start):
            yield from ((number, msg("github_untrusted", found[1])) for found in _UNTRUSTED.finditer(line))
        near = lines[max(0, start - 12):start - 1]
        if any(map(_CUSTOM_SHELL.match, near)) or any(re.match(r"\s*set\s+\+e\b", line) for line in script):
            continue
        yield from _searches(start, script)


def _scripts(lines: list[str]) -> Iterator[tuple[int, list[str]]]:
    """Returns scripts of steps with the number of their first line."""
    for index, line in enumerate(lines):
        run = _RUN.match(line)
        if run and not re.match(r"[|>]", run[2]):
            yield index + 1, [run[2]]
        elif run:
            end = next((number for number, inner in enumerate(lines[index + 1:], index + 1)
                        if inner.strip() and len(inner) - len(inner.lstrip()) <= len(run[1])), len(lines))
            yield index + 2, lines[index + 1:end]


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
