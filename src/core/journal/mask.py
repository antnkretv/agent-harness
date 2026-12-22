"""Masking of secret values."""

from collections.abc import Iterable

from ..config.effective import HIDDEN


def mask(text: str, secrets: Iterable[str]) -> str:
    """Replaces each secret value in the text."""
    # Длинное значение раньше: короткое бывает его частью.
    for secret in sorted(secrets, key=len, reverse=True):
        text = text.replace(secret, HIDDEN)
    return text
