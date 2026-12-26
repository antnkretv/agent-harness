"""Actions of the CI system and of other modules."""

from collections.abc import Mapping
from typing import Any

from core.api import call
from core.api.types import ApiError


def ask(action: str, input: Mapping[str, Any], extension: str | None = None) -> Any:
    """Returns the output of an action that has to succeed."""
    result = call(action, input, extension)
    if result["status"] == "success":
        return result["data"]
    if result["status"] == "error":
        cause = result["cause"]
    elif result["status"] == "failure":
        cause = "; ".join(finding["message"]["text"] for finding in result["findings"])
    else:
        cause = result["status"]
    raise ApiError(f"{action}: {cause}")
