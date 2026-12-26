"""ah-* files and hook entries are installed."""

import copy
from collections.abc import Iterator

from core.api import Finding

from ..gates.result import finding
from ..layout import entries, files, project
from ..messages import msg

_RULE = "agents/machine"


def check() -> Iterator[Finding]:
    """Names what differs from what ah sync puts."""
    root = project.root()
    differ = []
    for path, text in files.wanted(root).texts.items():
        try:
            same = (root / path).read_text(encoding="utf-8") == text
        except (OSError, ValueError):
            same = False
        if not same:
            differ.append(path)
    if differ:
        yield finding(_RULE, msg("files_differ", len(differ)), *differ, fix="ah sync")
    hooks, silent = entries.wanted()
    yield from (finding(_RULE, msg("hooks_entry_missing", agent)) for agent in silent)
    for path, needed in hooks.items():
        try:
            content = entries.read(path)
            before = copy.deepcopy(content)
            entries.put(content, needed)
        except ValueError:
            yield finding(_RULE, msg("hooks_file_invalid", path))
            continue
        if content != before:
            yield finding(_RULE, msg("hooks_entries_missing", path), fix="ah sync")
