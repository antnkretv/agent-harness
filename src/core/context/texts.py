"""Prompts and templates in effect: the project text replaces the kit one or is appended to it."""

import json
import re
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any, NamedTuple

from ..config.effective import Config
from ..lib.refusal import INVALID, Refusal
from ..registry.declarations import Owner, Registry

KINDS = {"prompt": ("prompts", ("contracts", "prompts")), "template": ("templates", ("templates",))}
"""Directory in .ah/ and directories of an owner by kind of text."""

_NAME = re.compile(r"[a-z][a-z0-9.-]*/[a-z][a-z0-9-]*")


class Part(NamedTuple):
    """Piece of an effective text."""

    file: Path
    text: str


def built_in(registry: Registry, kind: str, name: str) -> Path | None:
    """Returns the kit file of a text <owner>/<name>."""
    if not _NAME.fullmatch(name):
        return None
    owner, _, file = name.partition("/")
    release = registry.release
    owners: list[Mapping[str, Owner]] = [release.parts, release.modules, release.extensions, registry.built_in]
    return next((path for name in _chain(registry.built_in, owner) for found in owners if name in found
                 for directory in KINDS[kind][1] if (path := found[name].dir / directory / f"{file}.md").is_file()), None)


def find(config: Config, kind: str, name: str) -> list[Part]:
    """Returns parts of a prompt or template <owner>/<name>; empty when no owner has it."""
    owner, _, file = name.partition("/")
    if not _NAME.fullmatch(name):
        return []
    project_dir, own_dirs = KINDS[kind]
    extra: list[Path] = []
    for place in _chain(config.owners, owner):
        own = config.project.ah / project_dir / place
        extra[:0] = [path for path in (own / f"{file}.append.md",) if path.is_file()]
        # Расширения подменяют чужой текст файлом <каталог>/<владелец>/<имя>.md.
        found = [own, *(entry.extension.dir / project_dir / place for entry in config.entries),
                 *(base / directory for base in _owner_dirs(config, place) for directory in own_dirs)]
        main = next((path for base in found if (path := base / f"{file}.md").is_file()), None)
        if main:
            return [Part(path, _read(path)) for path in (main, *extra)]
    return []


def joined(parts: Sequence[Part]) -> str:
    """Returns the whole text."""
    return "\n".join(part.text.rstrip("\n") + "\n" for part in parts)


def substitute(text: str, values: Mapping[str, Any]) -> str:
    """Replaces ${Name} with values; an unknown name stays as is."""
    return re.sub(r"\$\{(\w+)\}", lambda found: _shown(values[found[1]]) if found[1] in values else found[0], text)


def _chain(owners: Mapping[str, Owner], name: str) -> list[str]:
    """Returns ids of an owner and of the one it is a piece of: a text missing in the piece is looked up there."""
    parent = owners[name].parent if name in owners else None
    return [name, parent.id] if parent else [name]


def _owner_dirs(config: Config, name: str) -> list[Path]:
    """Returns directories of an owner, the one of the project first."""
    entry = config.entry(name)
    release = config.registry.release
    found = [entry.extension.dir] if entry else []
    found += [release.modules[name].dir] if name in release.modules else []
    found += [config.owners[name].dir] if name in config.owners else []
    return found + ([release.parts[name].dir] if name in release.parts else [])


def _read(file: Path) -> str:
    try:
        return file.read_text(encoding="utf-8")
    except (OSError, ValueError) as error:
        raise Refusal(INVALID, f"{file}: {error}") from None


def _shown(value: Any) -> str:
    """Returns the text of a slot: a list has a line for each item."""
    if isinstance(value, list):
        # Продолжение многострочного пункта остается внутри него.
        return "\n".join("- " + _line(item).replace("\n", "\n  ") for item in value)
    return _line(value)


def _line(value: Any) -> str:
    if isinstance(value, dict):
        return "; ".join(f"{key}: {_plain(item)}" for key, item in value.items())
    return _plain(value)


def _plain(value: Any) -> str:
    if value is None:
        return ""
    return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
