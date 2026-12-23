"""Texts of the workflow for people from messages.env."""

from pathlib import Path

from core.api.messages import reader

msg = reader(Path(__file__).parents[1])
"""Returns the text of a key of the workflow with its values."""
