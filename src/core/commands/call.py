"""ah call: executes an action for a custom extension, JSON in and out."""

import json
import os
import sys
from pathlib import Path
from typing import Any

from ..cli.usage import Invocation
from ..config import current
from ..lib.process import CALLER_ENV
from ..lib.refusal import INVALID, NOT_CLEAN, UNAVAILABLE, Refusal
from ..registry import calls


def run(invocation: Invocation) -> int:
    config = current.valid()
    data = _read_json(invocation.text("file"))
    result = calls.call(config, os.environ.get(CALLER_ENV), invocation.text("module.action") or "", data)
    if result["status"] == "error":
        raise Refusal(UNAVAILABLE, result["cause"])
    print(json.dumps(result, ensure_ascii=False))
    return NOT_CLEAN if result["status"] == "failure" else 0


def _read_json(file: str | None) -> Any:
    source = file or "stdin"
    try:
        return json.loads(Path(file).read_text(encoding="utf-8") if file else sys.stdin.read())
    except (OSError, ValueError) as error:
        raise Refusal(INVALID, f"{source}: {error}") from None
