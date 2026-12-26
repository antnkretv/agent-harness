"""Files with rules and skills in the directories of agents."""

from collections.abc import Iterable, Iterator, Mapping
from pathlib import PurePosixPath
from typing import Any

from core.api import context

SHARED = ".agents/"
_OWN_PREFIX = "ah-"
"""Prefix of files the kit itself puts into agent directories."""


def of_project(masks: Iterable[str]) -> Iterator[str]:
    """Returns files of the project that match masks, without the files of the kit."""
    return (path for path in context.files(masks) if not any(part.startswith(_OWN_PREFIX) for part in PurePosixPath(path).parts[-2:]))


def masks(declarations: Iterable[Mapping[str, Any]]) -> Iterator[str]:
    """Globs of rules and skills in directories agents read."""
    for declaration in declarations:
        capabilities = declaration.get("capabilities", {})
        dirs, formats = capabilities.get("dirs", {}), capabilities.get("formats", {})
        rule, skill = formats.get("rule", {}).get("file"), formats.get("skill", {}).get("file")
        shared = [SHARED] if dirs.get("readsAgentsDir") else []
        if rule:
            yield from (f"{root}rules/**/{rule}" for root in [*shared, *filter(None, [dirs.get("native")])])
        if skill:
            yield from (f"{root}*/{skill}" for root in [*(f"{root}skills/" for root in shared),
                                                       *filter(None, [dirs.get("skills")])])
