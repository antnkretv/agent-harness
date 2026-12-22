"""Masking of secrets in texts for journals."""

from .types import ApiError
from ..refusal import raised_as


def mask(text: str) -> str:
    """Masks values of settings marked secret."""
    from ..config import current
    from ..journal.mask import mask as hide

    with raised_as(ApiError):
        return hide(text, current.load().secret_values())
