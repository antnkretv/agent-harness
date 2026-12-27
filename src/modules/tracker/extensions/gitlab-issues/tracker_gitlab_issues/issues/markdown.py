"""Difference between the Markdown of GitLab and the one of the kit."""

import re

_COMMAND = re.compile(r"^([ \t]*)/", re.MULTILINE)
_ESCAPED = re.compile(r"^([ \t]*)\\/", re.MULTILINE)
_FENCE = re.compile(r"^\s*(```|~~~)")
_BLOCK = re.compile(r"^ {0,3}([#|<]|(-{3,}|={3,}|\*{3,}|_{3,})\s*$)|^( {4}|\t)")
_OPENS = re.compile(r"^ {0,3}([#>|<]|[-*+] |\d+[.)] |(-{3,}|={3,}|\*{3,}|_{3,})\s*$)|^( {4}|\t)")


# Строку с косой черты GitLab исполняет как быструю команду, а соседние строки абзаца склеивает.
def sent(text: str) -> str:
    """Returns a text that GitLab shows line by line and does not execute."""
    lines = _COMMAND.sub(r"\1\\/", text).split("\n")
    for index in _continued(lines):
        if not lines[index].endswith(("\\", "  ")):
            lines[index] += "\\"
    return "\n".join(lines)


def read(text: str) -> str:
    """Returns the text before it was sent."""
    lines = text.split("\n")
    for index in _continued(lines):
        lines[index] = lines[index].removesuffix("\\")
    return _ESCAPED.sub(r"\1/", "\n".join(lines))


def _continued(lines: list[str]) -> list[int]:
    """Returns lines whose paragraph goes on in the next line."""
    found, fenced = [], False
    for index, (line, after) in enumerate(zip(lines, lines[1:])):
        if _FENCE.match(line):
            fenced = not fenced
        elif not (fenced or not line.strip() or not after.strip() or _BLOCK.match(line) or _OPENS.match(after)
                  or _FENCE.match(after)):
            found.append(index)
    return found
