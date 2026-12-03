from __future__ import annotations

import os
import sys

KIT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "kit")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def kit_file(path: str) -> str:
    return os.path.join(KIT, path)


if kit_file("scripts") not in sys.path:
    sys.path.insert(0, kit_file("scripts"))
import script_paths  # noqa: E402,F401
