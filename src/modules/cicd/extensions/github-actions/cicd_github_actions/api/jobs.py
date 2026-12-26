"""Starts of workflows of the repository."""

import json
from collections.abc import Mapping
from typing import Any

from core.api.types import ApiError

from . import client
from ..messages import msg


# Обрыв - ошибка без повтора: GitHub мог уже начать задание.
def start(workflow: str, ref: str, inputs: Mapping[str, str]) -> Any:
    """Starts a workflow by its file and returns the run."""
    found = client.answer("POST", f"actions/workflows/{workflow}/dispatches", {"ref": ref, "inputs": inputs, "return_run_details": True})
    if not found["body"]:   # старый GitHub Enterprise Server
        raise ApiError(msg("github_run_unnamed", workflow))
    return json.loads(found["body"])
