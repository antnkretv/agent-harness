"""Events the owners of the project declare."""

from collections.abc import Mapping
from types import ModuleType
from typing import Any

from core.config.effective import Config
from core.registry import code
from core.registry.calls import data_problem
from core.registry.declarations import Extension, Owner

from ..messages import msg
from .log import Draft

_OWN = "engine"


# События движка пишет только он сам.
def draft(config: Config, type_: str, data: Mapping[str, Any], stage: str | None, step: str | None) -> tuple[Draft, str | None]:
    """Returns an event of an owner with what is wrong in it."""
    prefix, _, name = type_.partition("/")
    owner = None if prefix == _OWN else config.owner(prefix)
    spec = owner.data.get("events", {}).get(name) if owner else None
    if owner is None or spec is None:
        return Draft(type_, data), msg("event_missing", type_)
    text = data_problem(data, spec["data"], _types(owner))
    return Draft(type_, data, stage, step, version=spec["version"]), f"{type_}: {text}" if text else None


def _types(owner: Owner) -> str | ModuleType | None:
    """Returns where the type names of an owner stand."""
    if isinstance(owner, Extension):
        return owner.module.id
    if owner.kind == "module":
        return owner.id
    root = owner.parent or owner
    path = root.dir / "types.py"
    return code.file(root, path) if path.is_file() else None
