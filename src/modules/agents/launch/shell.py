"""Command line of the CLI of an agent."""

import re
import shlex
import sys
from collections.abc import Sequence
from pathlib import Path


# Файл .cmd, который cmd.exe нашел в PATH по имени в кавычках, считает своим каталогом текущий и программу рядом с собой не найдет.
def line(command: Sequence[str], prompt: Path) -> str:
    """Returns a shell line that gives the CLI its prompt from a file."""
    name, *given = command
    return f"{' '.join([name, *map(_quoted, given)])} < {_quoted(str(prompt))}"


# cmd.exe считает \" концом кавычек и исполнил бы & за ними, а "" читает как конец и новое начало. %cd:~,% дает пустую строку и не
# дает раскрыть имя за %. Перенос строки обрезал бы команду.
def _quoted(word: str) -> str:
    if sys.platform != "win32":
        return shlex.quote(word)
    escaped = re.sub(r'(\\*)("|$)', lambda found: found[1] * 2 + found[2] * 2, re.sub(r"[\r\n]+", " ", word))
    return '"' + escaped.replace("%", "%%cd:~,%") + '"'
