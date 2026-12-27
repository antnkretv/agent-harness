"""Text of the kit in the Markdown of GitLab."""

import re

# Команда - слово после косой черты. Путь из одного слова от нее не отличить, у остальных за словом идет продолжение.
_COMMAND, _INERT = re.compile(r"^(\s*)(?=/\w+(?![\w/.-]))"), re.compile(r"^(\s*)\\(?=/\w+(?![\w/.-]))")
_FENCE = re.compile(r"^(?:[ \t>]|[-*+] |\d+[.)] )*(`{3,}(?=[^`]*$)|~{3,})")
_BLOCK = re.compile(r"^ {0,3}([#|<]|(-{3,}|={3,}|\*{3,}|_{3,})\s*$)|^( {4}|\t)")
_OPENS = re.compile(r"^ {0,3}([#>|<]|[-*+] |\d+[.)] |(-{3,}|={3,}|\*{3,}|_{3,})\s*$)|^( {4}|\t)")
_BREAK = "  "


# Строки абзаца GitLab склеивает, а команду исполняет от имени комплекта. Где у GitLab кончается код, точно не узнать,
# поэтому команда экранируется и в нем, а перевод строки держат пробелы: внутри кода их не видно.
def written(text: str) -> str:
    """Returns a text that GitLab shows line by line and does not execute."""
    lines = [_COMMAND.sub(r"\1\\", line) for line in _lines(text)]
    for index in _continued(lines):
        if not lines[index].endswith(("\\", _BREAK)):
            lines[index] += _BREAK
    return "\n".join(lines)


def read(text: str) -> str:
    """Returns the text that was written."""
    lines = _lines(text)
    for index in _continued(lines):
        lines[index] = lines[index].removesuffix(_BREAK)
    return "\n".join(_INERT.sub(r"\1", line) for line in lines)


# Пробелы, которые уже стояли в конце строки, чтение снимает, поэтому сравнивать хранимое с исходным текстом нельзя.
def stored(text: str) -> str:
    """Returns a text as it is read after it was written."""
    return read(written(text))


# CRLF оставляет правка описания на сайте, а одиночный CR GitLab удаляет до поиска команд.
def _lines(text: str) -> list[str]:
    return text.replace("\r", "").split("\n")


def _continued(lines: list[str]) -> list[int]:
    """Returns numbers of lines whose paragraph goes on in the next line."""
    found, opened = [], ""
    for index, (line, after) in enumerate(zip(lines, lines[1:])):
        fence = _FENCE.match(line)
        if opened:
            if fence and fence[1].startswith(opened) and not line[fence.end():].strip():
                opened = ""
        elif fence:
            opened = fence[1]
        elif not (not line.strip() or not after.strip() or _BLOCK.match(line) or _OPENS.match(after) or _FENCE.match(after)):
            found.append(index)
    return found
