"""Text of the kit in the Markdown of GitLab."""

import re

_COMMAND, _INERT = re.compile(r"^([ \t]*)/", re.MULTILINE), re.compile(r"^([ \t]*)\\/", re.MULTILINE)
_FENCE = re.compile(r"^\s*(```|~~~)")
_BLOCK = re.compile(r"^ {0,3}([#|<]|(-{3,}|={3,}|\*{3,}|_{3,})\s*$)|^( {4}|\t)")
_OPENS = re.compile(r"^ {0,3}([#>|<]|[-*+] |\d+[.)] |(-{3,}|={3,}|\*{3,}|_{3,})\s*$)|^( {4}|\t)")


# Строки абзаца GitLab склеивает, а строку с косой чертой в начале исполняет как команду.
def written(text: str) -> str:
    """Returns a text that GitLab shows line by line and does not execute."""
    lines = _COMMAND.sub(r"\1\\/", text).split("\n")
    for index in _continued(lines):
        if not lines[index].endswith(("\\", "  ")):
            lines[index] += "\\"
    return "\n".join(lines)


# Правка описания на сайте оставляет в нем перевод строки CRLF.
def read(text: str) -> str:
    """Returns the text that was written."""
    lines = text.replace("\r\n", "\n").split("\n")
    for index in _continued(lines):
        lines[index] = lines[index].removesuffix("\\")
    return _INERT.sub(r"\1/", "\n".join(lines))


def _continued(lines: list[str]) -> list[int]:
    """Returns numbers of lines whose paragraph goes on in the next line."""
    found, fence = [], False
    for index, (line, after) in enumerate(zip(lines, lines[1:])):
        if _FENCE.match(line):
            fence = not fence
        elif not (fence or not line.strip() or not after.strip() or _BLOCK.match(line) or _OPENS.match(after) or _FENCE.match(after)):
            found.append(index)
    return found
