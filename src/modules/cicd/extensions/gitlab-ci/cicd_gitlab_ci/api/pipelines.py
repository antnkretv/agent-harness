"""Pipelines the kit starts."""

import json
from collections.abc import Iterable, Mapping
from typing import Any

from . import client


# Обрыв - ошибка без повтора: GitLab мог уже начать pipeline.
def start(ref: str, given: Mapping[str, Any]) -> Any:
    """Starts a pipeline on a branch or a tag."""
    return json.loads(client.answer("POST", "pipeline", {"ref": ref, **given})["body"])


def variables(pipeline: Any) -> dict[str, str]:
    """Returns the variables a pipeline was started with."""
    found: Iterable[Any] = client.get(f"pipelines/{pipeline}/variables")
    return {item["key"]: item["value"] for item in found}
