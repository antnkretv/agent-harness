"""Masking of secret values."""

from collections.abc import Collection
from typing import Any

HIDDEN = "***"
"""What a secret value is shown as."""


def mask(text: str, secrets: Collection[str]) -> str:
    """Replaces each secret value in the text."""
    # Длинное значение раньше: короткое бывает его частью.
    for secret in sorted(secrets, key=len, reverse=True):
        text = text.replace(secret, HIDDEN)
    return text


def mask_json(value: Any, secrets: Collection[str]) -> Any:
    """Replaces each secret value in the strings of a JSON value."""
    if isinstance(value, str):
        return mask(value, secrets)
    if isinstance(value, dict):
        return {key: mask_json(item, secrets) for key, item in value.items()}
    return [mask_json(item, secrets) for item in value] if isinstance(value, list) else value
