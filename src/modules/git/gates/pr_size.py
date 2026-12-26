"""Gate git/pr-size: a PR stays within the limits of files and lines."""

import re

from core.api import GateResult
from core.api.types import GateInput

from ..messages import msg
from ..repo import local
from .result import finding, result

_RECORD = re.compile(r"(\d+|-)\t(\d+|-)\t(.*)\Z", re.DOTALL)


def gate(input: GateInput) -> GateResult:
    sizes, limits = _sizes(input["base"], {*input["files"]}), input["params"]
    found = []
    if len(sizes) > limits["files"]:
        found.append(finding(input["gate"], msg("size_files", len(sizes), limits["files"])))
    if (lines := sum(sizes.values())) > limits["lines"]:
        found.append(finding(input["gate"], msg("size_lines", lines, limits["lines"])))
    return result(input["gate"], found)


def _sizes(base: str, files: set[str]) -> dict[str, int]:
    """Returns changed lines by file, a renamed file counts once."""
    parts = iter(local.git("diff", "--numstat", "--no-ext-diff", "--find-renames", "-z", base).split("\0"))
    sizes: dict[str, int] = {}
    for part in parts:
        found = _RECORD.search(part)
        if not found:   # предупреждение git о большом диффе
            continue
        added, deleted, path = found.groups()
        if not path:   # у переименованного файла прежний и новый путь идут отдельно
            next(parts)
            path = next(parts)
        if path in files:
            sizes[path] = sum(int(count) for count in (added, deleted) if count.isdigit())
    top = local.top()
    for path in files.intersection(local.names("ls-files", "--full-name", "--others", "--exclude-standard", "-z", cwd=top)):
        sizes[path] = (top / path).read_bytes().count(b"\n") if (top / path).is_file() else 0
    return sizes
