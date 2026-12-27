"""Text of the kit in the Markdown of GitLab."""

import re

_COMMAND, _INERT = re.compile(r"^( {0,3})/"), re.compile(r"^( {0,3})\\/")
_FENCE = re.compile(r"^\s*(```|~~~)")
_BLOCK = re.compile(r"^ {0,3}([#|<]|(-{3,}|={3,}|\*{3,}|_{3,})\s*$)|^( {4}|\t)")
_OPENS = re.compile(r"^ {0,3}([#>|<]|[-*+] |\d+[.)] |(-{3,}|={3,}|\*{3,}|_{3,})\s*$)|^( {4}|\t)")


# Строки абзаца GitLab склеивает, а строку с косой чертой в начале исполняет как команду.
def written(text: str) -> str:
    """Returns a text that GitLab shows line by line and does not execute."""
    lines = _outside_code(text.split("\n"), _COMMAND, r"\1\\/")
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
    return "\n".join(_outside_code(lines, _INERT, r"\1/"))


# Черту, которая уже стояла в конце строки, чтение снимает, поэтому сравнивать хранимое с исходным текстом нельзя.
def stored(text: str) -> str:
    """Returns a text as it is read after it was written."""
    return read(written(text))


def _outside_code(lines: list[str], pattern: re.Pattern[str], put: str) -> list[str]:
    """Replaces a pattern in lines outside of code blocks."""
    found, fence = [], False
    for line in lines:
        if _FENCE.match(line):
            fence = not fence
        found.append(line if fence else pattern.sub(put, line))
    return found


def _continued(lines: list[str]) -> list[int]:
    """Returns numbers of lines whose paragraph goes on in the next line."""
    found, fence = [], False
    for index, (line, after) in enumerate(zip(lines, lines[1:])):
        if _FENCE.match(line):
            fence = not fence
        elif not (fence or not line.strip() or not after.strip() or _BLOCK.match(line) or _OPENS.match(after) or _FENCE.match(after)):
            found.append(index)
    return found
