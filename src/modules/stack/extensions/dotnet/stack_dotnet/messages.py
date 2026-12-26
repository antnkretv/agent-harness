"""Texts of the extension for people from messages.env."""

from pathlib import Path

from core.api import secrets
from core.api.messages import reader

msg = reader(Path(__file__).parent)
"""Returns the text of a key of the extension with its values."""


# Обрезанный секрет маска не узнает, поэтому она идет первой.
def tail(output: str) -> str:
    """Returns the end of an output of a command with secrets masked."""
    return secrets.mask(output).strip()[-2000:]
