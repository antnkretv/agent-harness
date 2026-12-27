"""Gate ci-names: a job and a stage have one spelling of their names in all files."""

import re

from core.api import GateResult, context
from core.api.types import GateInput

from ..files import project
from ..messages import msg
from .found import changed, finding, result

_NAME = re.compile(r"^(?:\s+stage:\s*([^\s#][^#]*?)|([^\s#.-][^#]*?):(?:\s.*)?)\s*(?:#.*)?$")
_WORDS = {"default", "include", "stages", "variables", "workflow", "spec", "image", "services", "cache", "before_script", "after_script"}


# Написания сверяются со всеми файлами, а не только с измененными.
def gate(input: GateInput) -> GateResult:
    found: dict[tuple[bool, str], dict[str, tuple[str, int]]] = {}
    for file, text in project.texts(context.files(project.MASKS) if changed(input["files"]) else []).items():
        for number, line in enumerate(text.splitlines(), 1):
            place = _NAME.match(line)
            name = (place[1] or place[2]).strip("'\"") if place else ""
            if name and name not in _WORDS:
                found.setdefault((bool(place and place[1]), re.sub(r"[\W_]", "", name.lower())), {}).setdefault(name, (file, number))
    return result(input["gate"], (
        finding(input["gate"], msg("gitlab_names", ", ".join(f"{name!r} ({file}:{line})" for name, (file, line) in names.items())),
                *next(reversed(names.values())))
        for (_, key), names in found.items() if key and len(names) > 1))
