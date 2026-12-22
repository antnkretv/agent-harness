"""Workflows, prompts and templates in effect: the project text replaces the kit one or is appended to it."""

import re
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import NamedTuple

from ..config.effective import Config
from ..refusal import INVALID, Refusal
from ..registry.declarations import Owner, Release

KINDS = {"prompt": ("prompts", ("contracts", "prompts")), "template": ("templates", ("templates",))}
"""Directory in .ah/ and directories of an owner by kind of text."""

_NAME = re.compile(r"[a-z][a-z0-9.-]*/[a-z][a-z0-9-]*")


class Part(NamedTuple):
    """Piece of an effective text."""

    file: Path
    text: str


def _owner_dirs(config: Config, name: str) -> list[Path]:
    """Returns directories of an owner, the one of the project first."""
    entry = config.entry(name)
    release = config.registry.release
    found = [entry.extension.dir] if entry else []
    found += [release.modules[name].dir] if name in release.modules else []
    found += [config.registry.workflow_dirs[name]] if name in config.registry.workflow_dirs else []
    return found + ([release.core.dir] if name == release.core.id else [])


def built_in(release: Release, kind: str, name: str) -> Path | None:
    """Returns the kit file of a text <owner>/<name>."""
    if not _NAME.fullmatch(name):
        return None
    owner, _, file = name.partition("/")
    owners: list[Owner] = [release.core, *release.modules.values(), *release.extensions.values()]
    dirs = [item.dir for item in owners if item.id == owner] + [release.dir / "workflows" / owner]
    return next((path for base in dirs for directory in KINDS[kind][1]
                 if (path := base / directory / f"{file}.md").is_file()), None)


def find(config: Config, kind: str, name: str) -> list[Part]:
    """Returns parts of a prompt or template <owner>/<name>; empty when no owner has it."""
    owner, _, file = name.partition("/")
    if not _NAME.fullmatch(name):
        return []
    project_dir, own_dirs = KINDS[kind]
    places = [config.project.ah / project_dir / owner]
    # Расширения подменяют чужой текст файлом <каталог>/<владелец>/<имя>.md, методология - раньше остальных.
    entries = sorted(config.entries, key=lambda entry: "procedures" not in entry.extension.data)
    places += [entry.extension.dir / project_dir / owner for entry in entries]
    places += [base / directory for base in _owner_dirs(config, owner) for directory in own_dirs]
    main = next((path for place in places if (path := place / f"{file}.md").is_file()), None)
    extra = places[0] / f"{file}.append.md"
    files = [main, extra] if main and extra.is_file() else [main]
    return [Part(path, _read(path)) for path in files if path]


def _read(file: Path) -> str:
    try:
        return file.read_text(encoding="utf-8")
    except (OSError, ValueError) as error:
        raise Refusal(INVALID, f"{file}: {error}") from None


def joined(parts: Sequence[Part]) -> str:
    """Returns the whole text."""
    return "\n".join(part.text.rstrip("\n") + "\n" for part in parts)


def substitute(text: str, values: Mapping[str, str]) -> str:
    """Replaces ${Name} with values; an unknown name stays as is."""
    return re.sub(r"\$\{(\w+)\}", lambda found: values.get(found[1], found[0]), text)
