from __future__ import annotations

import functools
import json
import os
import re
import sys

if os.path.dirname(os.path.abspath(__file__)) not in sys.path:
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from manifest import KIT, root  # noqa: E402

PROJECT = ".harness/project/templates/"
NAME = re.compile(r"[A-Z][A-Za-z0-9]*")
VARIABLE = re.compile(r"\$\{(" + NAME.pattern + r")\}")


def kit_file(name: str) -> str:
    return os.path.join(KIT, "templates", *name.split("/")) + ".md"


@functools.cache
def overrides() -> dict[str, list[str]]:
    with open(os.path.join(KIT, "templates", "variables.json"), encoding="utf-8") as handle:
        return dict(json.load(handle).get("overrides") or {})


def project_file(name: str) -> str:
    return os.path.join(root(), PROJECT, *name.split("/")) + ".md"


def template_file(name: str) -> str:
    found = project_file(name)
    return found if name in overrides() and os.path.isfile(found) else kit_file(name)


def read(name: str) -> str:
    with open(template_file(name), encoding="utf-8") as handle:
        text = handle.read()
    return text[:-1] if text.endswith("\n") else text


def names(text: str) -> list[str]:
    return VARIABLE.findall(text)
