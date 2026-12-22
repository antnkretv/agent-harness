"""Copies of kit texts in the project."""

import difflib
import shutil
from collections.abc import Iterator
from pathlib import Path

from ..config.effective import Config
from ..context.texts import KINDS, built_in
from ..refusal import INVALID, Refusal
from ..registry.declarations import Release


def eject(config: Config, kind: str, name: str) -> Path:
    """Copies a kit workflow, prompt or template into .ah/ and returns the copy."""
    release = config.registry.release
    if kind == "workflow":
        source = release.dir / "workflows" / name
        found = (source / "workflow.yaml").is_file() and "/" not in name
        target = config.project.ah / "workflows" / name
    else:
        path = built_in(release, kind, name)
        found = path is not None
        source = path or release.dir
        target = config.project.ah / KINDS[kind][0] / f"{name}.md"
    if not found:
        raise Refusal(INVALID, f"the kit has no {kind} {name}")
    if target.exists():
        copy = target.relative_to(config.project.root)
        raise Refusal(INVALID, f"{copy} exists. Delete it to copy the kit {kind} again")
    target.parent.mkdir(parents=True, exist_ok=True)
    if kind == "workflow":
        shutil.copytree(source, target, ignore=shutil.ignore_patterns("__pycache__"))
    else:
        shutil.copyfile(source, target)
    return target


def _pairs(ah: Path, release: Release) -> Iterator[tuple[Path, Path]]:
    """Returns project copies with their kit originals."""
    for workflow in sorted((ah / "workflows").glob("*/workflow.yaml")):
        original = release.dir / "workflows" / workflow.parent.name
        if original.is_dir():
            files = {path.relative_to(base) for base in (original, workflow.parent) for path in base.rglob("*")
                     if path.is_file() and "__pycache__" not in path.parts}
            yield from ((workflow.parent / file, original / file) for file in sorted(files))
    for kind, (directory, _) in KINDS.items():
        for copy in sorted((ah / directory).glob("*/*.md")):
            text = built_in(release, kind, f"{copy.parent.name}/{copy.stem}")
            if text:
                yield copy, text


def _lines(path: Path) -> list[str]:
    return path.read_text(encoding="utf-8", errors="replace").splitlines() if path.is_file() else []


def differing(ah: Path, release: Release) -> Iterator[tuple[Path, Path]]:
    """Returns copies that differ from the kit text."""
    yield from ((copy, original) for copy, original in _pairs(ah, release) if _lines(copy) != _lines(original))


def diff(old: Path, new: Path, name: str) -> list[str]:
    """Returns a unified diff of two versions of one file."""
    return list(difflib.unified_diff(_lines(old), _lines(new), f"a/{name}", f"b/{name}", lineterm=""))
