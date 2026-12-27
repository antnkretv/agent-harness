"""Text of the kit in the Markdown of GitLab."""

import re

# Команда - слово после косой черты, а у пути за словом идет его продолжение.
_COMMAND, _INERT = re.compile(r"^([ \t]*)(?=/\w+(?![\w/.-]))"), re.compile(r"^([ \t]*)\\(?=/\w+(?![\w/.-]))")
_FENCE = re.compile(r"^(?:[ \t>]|[-*+] |\d+[.)] )*(?:```|~~~)")
_BLOCK = re.compile(r"^ {0,3}([#|<]|(-{3,}|={3,}|\*{3,}|_{3,})\s*$)|^( {4}|\t)")
_OPENS = re.compile(r"^ {0,3}([#>|<]|[-*+] |\d+[.)] |(-{3,}|={3,}|\*{3,}|_{3,})\s*$)|^( {4}|\t)")
_BREAK = "  "


# Строки абзаца GitLab склеивает, а команду исполняет от имени комплекта. Где у GitLab кончается код, точно не узнать,
# поэтому команда экранируется и в нем, а перевод строки держат пробелы: внутри кода их не видно.
def written(text: str) -> str:
    """Returns a text that GitLab shows line by line and does not execute."""
    lines = [_COMMAND.sub(r"\1\\", line) for line in text.split("\n")]
    for index in _continued(lines):
        if not lines[index].endswith(("\\", _BREAK)):
            lines[index] += _BREAK
    return "\n".join(lines)


# Правка описания на сайте оставляет в нем перевод строки CRLF.
def read(text: str) -> str:
    """Returns the text that was written."""
    lines = text.replace("\r\n", "\n").split("\n")
    for index in _continued(lines):
        lines[index] = lines[index].removesuffix(_BREAK)
    return "\n".join(_INERT.sub(r"\1", line) for line in lines)


# Пробелы, которые уже стояли в конце строки, чтение снимает, поэтому сравнивать хранимое с исходным текстом нельзя.
def stored(text: str) -> str:
    """Returns a text as it is read after it was written."""
    return read(written(text))


def _continued(lines: list[str]) -> list[int]:
    """Returns numbers of lines whose paragraph goes on in the next line."""
    found, fence = [], False
    for index, (line, after) in enumerate(zip(lines, lines[1:])):
        if _FENCE.match(line):
            fence = not fence
        elif not (fence or not line.strip() or not after.strip() or _BLOCK.match(line) or _OPENS.match(after) or _FENCE.match(after)):
            found.append(index)
    return found
