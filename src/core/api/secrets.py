"""Masking of secrets."""

from .types import ApiError
from ..lib.refusal import raised_as


def mask(text: str) -> str:
    """Masks values of settings marked secret."""
    from ..config import current
    from ..lib.mask import mask as hide

    with raised_as(ApiError):
        return hide(text, current.load().secret_values())
