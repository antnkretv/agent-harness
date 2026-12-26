"""Texts of the extension for people from messages.env."""

from pathlib import Path

from core.api.messages import reader

msg = reader(Path(__file__).parent)
"""Returns the text of a key of the extension with its values."""
