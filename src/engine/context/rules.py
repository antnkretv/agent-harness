"""Registry of project rules .ah/registry.yaml and its drift from the files."""

import hashlib
from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import Any

from core.config.effective import Config
from core.context import git
from core.context.masks import matching
from core.lib import yaml
from core.lib.json_schema import describe
from core.lib.refusal import INVALID, Refusal

from ..messages import msg

def read(config: Config) -> dict[str, Any] | None:
    """Returns the registry of the project."""
    file = config.project.ah / "registry.yaml"
    try:
        data = yaml.load(file.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as error:
        raise Refusal(INVALID, f"{file}: {error}") from None
    problems = config.registry.release.schemas.check(data, "registry")
    if problems:
        raise Refusal(INVALID, f"{file}: {describe(problems)}")
    registry: dict[str, Any] = data
    return registry


def listed(registry: Mapping[str, Any]) -> Iterator[tuple[Mapping[str, Any], str]]:
    """Returns every path or mask of the registry with its entry."""
    for section in ("rules", "knowledge", "skills"):
        for entry in registry.get(section, []):
            for path in entry["path"] if isinstance(entry["path"], list) else [entry["path"]]:
                yield entry, path


def known_skill(config: Config, name: str) -> bool:
    """Tells whether the registry has a skill."""
    return any(entry["id"] == name for entry in (read(config) or {}).get("skills", []))


def drift(config: Config) -> Iterator[tuple[str, str]]:
    """Returns differences between the registry and the files of the base branch: path and problem."""
    registry = read(config)
    if registry is None:
        return
    workdir: Path = config.project.workdir
    base = git.base_branch(config)
    ref = next(iter(git.base_refs(workdir, base)), "HEAD")
    files = git.files(workdir)
    for entry, path in listed(registry):
        if any(char in path for char in "*?{["):
            if not matching(files, [path]):
                yield path, msg("rule_path_empty", entry["id"])
            continue
        content = git.read_at(workdir, ref, path)
        if content is None:
            yield path, msg("rule_not_in_base", entry["id"], base)
        elif "hash" in entry and not hashlib.sha256(content).hexdigest().startswith(entry["hash"]):
            yield path, msg("rule_hash_differs", entry["id"])
