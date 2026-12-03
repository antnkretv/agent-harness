from __future__ import annotations

import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from manifest import harness_file  # noqa: E402
from message_format import format_message, load  # noqa: E402

REGISTRY = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "messages.env")
PROJECT_REGISTRY = harness_file("project/messages.env")
PROJECT_TEMPLATES = load(PROJECT_REGISTRY)
TEMPLATES = {**load(REGISTRY), **PROJECT_TEMPLATES}


def msg(key: str, *args: object) -> str:
    return format_message(TEMPLATES, key, *args)


def title_key(kind: str, ident: str) -> str:
    return f"title_{kind}_" + re.sub(r"[^a-z0-9]+", "_", ident.lower())


def title(kind: str, ident: str) -> str:
    return msg(title_key(kind, ident))
