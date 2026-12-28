"""Command line of the CLI of an agent."""

import shlex
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path


def line(command: Sequence[str], prompt: Path) -> str:
    """Returns a shell line that gives the CLI its prompt from a file."""
    *words, file = [_quoted(word) for word in (*command, str(prompt))]
    return f"{' '.join(words)} < {file}"


# list2cmdline берет в кавычки только слова с пробелом, а cmd.exe вне кавычек исполнил бы и &.
def _quoted(word: str) -> str:
    return subprocess.list2cmdline([f" {word}"]).replace(" ", "", 1) if sys.platform == "win32" else shlex.quote(word)
