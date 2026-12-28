"""Command line of the CLI of an agent."""

import re
import shlex
import sys
from collections.abc import Sequence
from pathlib import Path


def line(command: Sequence[str], prompt: Path) -> str:
    """Returns a shell line that gives the CLI its prompt from a file."""
    return f"{' '.join(map(_quoted, command))} < {_quoted(str(prompt))}"


# cmd.exe считает \" концом кавычек и исполнил бы & за ними, а "" читает как конец и новое начало. %cd:~,% дает пустую строку и не
# дает раскрыть имя за %. Перенос строки обрезал бы команду.
def _quoted(word: str) -> str:
    if sys.platform != "win32":
        return shlex.quote(word)
    escaped = re.sub(r'(\\*)("|$)', lambda found: found[1] * 2 + found[2] * 2, " ".join(word.splitlines()))
    return '"' + escaped.replace("%", "%%cd:~,%") + '"'
