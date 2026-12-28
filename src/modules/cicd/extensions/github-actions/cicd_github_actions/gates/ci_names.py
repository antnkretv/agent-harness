"""Gate ci-names: a step has one spelling of its name in all workflows."""

import re

from core.api import GateResult, context
from core.api.types import GateInput

from ..files import project
from ..messages import msg
from .found import changed, finding, result

_STEP = re.compile(r"^\s*-\s+name:\s*(\S.*?)\s*$")


# Написания сверяются со всеми файлами, а не только с измененными.
def gate(input: GateInput) -> GateResult:
    found: dict[str, dict[str, tuple[str, int]]] = {}
    for file, text in project.texts(context.files(project.MASKS) if changed(input["files"]) else []).items():
        for number, line in enumerate(text.splitlines(), 1):
            if step := _STEP.match(line):
                name = step[1].strip("'\"")
                found.setdefault(re.sub(r"[\W_]", "", name.lower()), {}).setdefault(name, (file, number))
    return result(input["gate"], (
        finding(input["gate"], msg("github_names", ", ".join(f"{name!r} ({file}:{line})" for name, (file, line) in names.items())),
                *next(reversed(names.values())))
        for key, names in found.items() if key and len(names) > 1))
