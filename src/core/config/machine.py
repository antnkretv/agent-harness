"""Files of the developer machine and the directory of the running release."""

import json
import os
import re
import sys
from pathlib import Path
from typing import Any

RELEASE = Path(__file__).resolve().parents[2]
"""Directory of the release this code belongs to."""


def cache() -> Path:
    """Returns the directory with cached releases and tools."""
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Caches" / "agent-harness"
    if sys.platform == "win32":
        return Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local") / "agent-harness"
    return Path.home() / ".cache" / "agent-harness"


def tools() -> Path:
    """Returns the directory with cached tools."""
    return cache() / "tools"


def system() -> str:
    """Returns the name of this system in declarations."""
    return {"linux": "linux", "darwin": "macos", "win32": "windows"}.get(sys.platform, sys.platform)


def config_file() -> Path:
    """Returns the machine config."""
    return Path.home() / ".config" / "agent-harness" / "config.yaml"


def state() -> Path:
    """Returns the directory of the machine state."""
    return Path.home() / ".local" / "state" / "agent-harness"


def kit() -> dict[str, Any]:
    """Returns kit.json of the running release."""
    data: dict[str, Any] = json.loads((RELEASE / "kit.json").read_text(encoding="utf-8"))
    return data


def without_login(address: str) -> str:
    """Returns an address without the user name and password."""
    return re.sub(r"^([^:/]+://)?.*@", r"\1", address)
