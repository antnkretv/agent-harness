"""Texts of the engine for people from messages.env."""

from pathlib import Path

from core.messages import reader

msg = reader(Path(__file__).parent)
"""Returns the text of a key of the engine with its values."""
