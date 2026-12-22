"""Registry of project rules .ah/registry.yaml and its drift from the files."""

import hashlib
from collections.abc import Iterator, Mapping
from pathlib import Path, PurePosixPath
from typing import Any

from ..config.effective import Config
from ..lib import yaml
from ..lib.json_schema import describe
from ..names import AGENTS, BASE
from ..refusal import INVALID, Refusal
from . import git
from .masks import matching

OWN_PREFIX = "ah-"
"""Prefix of files the kit itself puts into agent directories."""


def read(config: Config) -> dict[str, Any] | None:
    """Returns the registry; None when the project has none."""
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


def _agent_masks(config: Config) -> Iterator[str]:
    """Globs of rules and skills in directories the enabled agents read."""
    for extension in config.of(AGENTS):
        capabilities: Mapping[str, Any] = extension.data.get("capabilities", {})
        dirs, formats = capabilities.get("dirs", {}), capabilities.get("formats", {})
        rule, skill = formats.get("rule", {}).get("file"), formats.get("skill", {}).get("file")
        roots = [".agents/"] if dirs.get("readsAgentsDir") else []
        if rule:
            yield from (f"{root}rules/**/{rule}" for root in [*roots, *filter(None, [dirs.get("native")])])
        if skill:
            yield from (f"{root}*/{skill}" for root in [*(f"{r}skills/" for r in roots),
                                                       *filter(None, [dirs.get("skills")])])


def drift(config: Config) -> Iterator[tuple[str, str]]:
    """Returns differences between the registry and the files of the base branch: path and problem."""
    registry = read(config)
    if registry is None:
        return
    workdir: Path = config.project.workdir
    base = config.values.at(tuple(BASE.split("."))) or git.default_branch(workdir)
    ref = next(iter(git.base_refs(workdir, base)), "HEAD")
    listed = set()
    for entry in (item for section in ("rules", "knowledge", "skills") for item in registry.get(section, [])):
        paths = entry["path"] if isinstance(entry["path"], list) else [entry["path"]]
        for path in paths:
            listed.add(path)
            if any(char in path for char in "*?{["):
                if not matching(git.files(workdir), [path]):
                    yield path, f"no file matches the path of {entry['id']}"
                continue
            content = git.read_at(workdir, ref, path)
            if content is None:
                yield path, f"the file of {entry['id']} is not in {base}"
            elif "hash" in entry and not hashlib.sha256(content).hexdigest().startswith(entry["hash"]):
                yield path, f"the file of {entry['id']} differs from its hash in the registry"
    for path in matching(git.files(workdir), _agent_masks(config)):
        own = any(part.startswith(OWN_PREFIX) for part in PurePosixPath(path).parts[-2:])
        if path not in listed and not own:
            yield path, "the file is not in the registry"
