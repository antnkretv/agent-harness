"""Text of the kit in the Markdown of GitLab."""

import re

_COMMAND, _INERT = re.compile(r"^([ \t]*)/"), re.compile(r"^([ \t]*)\\/")
_FENCE = re.compile(r"^(?:[ \t>]|[-*+] |\d+[.)] )*(`{3,}|~{3,})")
_HTML = re.compile(r"^ {0,3}<(?!!--.*-->)")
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
    return [line if code else pattern.sub(put, line) for line, code in zip(lines, _code(lines), strict=True)]


def _continued(lines: list[str]) -> list[int]:
    """Returns numbers of lines whose paragraph goes on in the next line."""
    return [index for index, (line, after, code) in enumerate(zip(lines, lines[1:], _code(lines)))
            if not (code is not False or not line.strip() or not after.strip() or _BLOCK.match(line) or _OPENS.match(after)
                    or _FENCE.match(line) or _FENCE.match(after))]


# Команду внутри мнимого блока GitLab исполнил бы, а черта в конце строки испортила бы настоящий. Блок с отступом кончается
# вместе со своим списком, HTML забирает ограждение себе: после них и в незакрытом блоке границы неизвестны.
def _code(lines: list[str]) -> list[bool | None]:
    """Tells which lines belong to a closed code block, None where that is unknown."""
    found: list[bool | None] = []
    while len(found) < len(lines):
        rest = lines[len(found):]
        opened = _FENCE.match(rest[0])
        size = 1
        if opened and not (opened[1][0] == "`" and "`" in rest[0][opened.end():]):
            closing = re.compile(rf"^ {{0,3}}{opened[1][0]}{{{len(opened[1])},}}\s*$")
            size = next((number for number, line in enumerate(rest[1:], 2) if closing.match(line)), 0)
        if not size or opened and opened.start(1) or _HTML.match(rest[0]):
            return found + [None] * len(rest)
        found += [size > 1] * size
    return found
