"""Copies of kit texts in the project."""

import difflib
import shutil
from collections.abc import Iterator
from pathlib import Path

from ..config.effective import Config
from ..context.texts import KINDS, built_in
from ..lib.refusal import INVALID, Refusal
from ..messages import msg
from ..registry.declarations import Owner


def eject(config: Config, kind: str, name: str) -> Path:
    """Copies a kit prompt or template into .ah/ and returns the copy."""
    source = built_in(config.registry, kind, name)
    if source is None:
        raise Refusal(INVALID, msg("kit_has_no", kind, name))
    return copy_of(config, kind, source, config.project.ah / KINDS[kind][0] / f"{name}.md")


# Файлы проекта рядом с копией остаются, ни один не перезаписан.
def copy_of(config: Config, kind: str, source: Path, target: Path) -> Path:
    """Copies a kit file or directory."""
    files = [target / file for file in owner_files(source)] if source.is_dir() else [target]
    taken = next((file for file in files if file.exists()), None)
    if taken:
        raise Refusal(INVALID, msg("copy_exists", taken.relative_to(config.project.root), kind))
    target.parent.mkdir(parents=True, exist_ok=True)
    if source.is_dir():
        shutil.copytree(source, target, ignore=shutil.ignore_patterns("__pycache__"), dirs_exist_ok=True)
    else:
        shutil.copyfile(source, target)
    return target


# Часть владельца идет вместе с целым.
def ejected_owners(config: Config) -> Iterator[tuple[Owner, Owner]]:
    """Returns owners of parts that replace a built-in one, with the original."""
    for name, original in config.registry.built_in.items():
        if original.parent is None and config.owners[name].dir != original.dir:
            yield config.owners[name], original


def owner_files(*directories: Path) -> list[Path]:
    """Returns relative paths of files in any of the directories."""
    return sorted({path.relative_to(base) for base in directories for path in base.rglob("*")
                   if path.is_file() and "__pycache__" not in path.parts})


def differing(config: Config) -> Iterator[tuple[Path, Path]]:
    """Returns copies that differ from the kit text."""
    yield from ((copy, original) for copy, original in _pairs(config) if _lines(copy) != _lines(original))


def diff(old: Path, new: Path, name: str) -> list[str]:
    """Returns a unified diff of two versions of one file."""
    return list(difflib.unified_diff(_lines(old), _lines(new), f"a/{name}", f"b/{name}", lineterm=""))


def _pairs(config: Config) -> Iterator[tuple[Path, Path]]:
    """Returns project copies with their kit originals."""
    own = [owner.dir for name, owner in config.owners.items() if owner.parent and name not in config.registry.built_in]
    for copy, original in ejected_owners(config):
        yield from ((copy.dir / file, original.dir / file) for file in owner_files(copy.dir, original.dir)
                    if not any((copy.dir / file).is_relative_to(directory) for directory in own))
    for kind, (directory, _) in KINDS.items():
        for text in sorted((config.project.ah / directory).glob("*/*.md")):
            kit = built_in(config.registry, kind, f"{text.parent.name}/{text.stem}")
            if kit:
                yield text, kit


def _lines(path: Path) -> list[str]:
    return path.read_text(encoding="utf-8", errors="replace").splitlines() if path.is_file() else []
