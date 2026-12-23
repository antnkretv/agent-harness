"""Events the owners of the project declare."""

from collections.abc import Mapping
from types import ModuleType
from typing import Any

from core.config.effective import Config
from core.registry import code
from core.registry.declarations import Extension, Owner
from core.registry.typecheck import named, problem, short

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
    text = _problem(data, spec["data"], _types(config, owner))
    return Draft(type_, data, stage, step, version=spec["version"]), f"{type_}: {text}" if text else None


def _problem(data: Mapping[str, Any], declared: str | Mapping[str, str], types: str | ModuleType | None) -> str | None:
    """Checks data against their declaration: a type name or a map of fields to types."""
    if isinstance(declared, str):
        return problem(data, named(declared, types))
    extra = next((name for name in data if name not in declared), None)
    if extra is not None:
        return msg("event_field_unknown", extra)
    for name, spec in declared.items():
        text = problem(data[name], short(spec, types), name) if name in data else msg("event_field_missing", name)
        if text:
            return text
    return None


def _types(config: Config, owner: Owner) -> str | ModuleType | None:
    """Returns where the type names of an owner stand."""
    if isinstance(owner, Extension):
        return owner.module.id
    if owner.kind == "module":
        return owner.id
    root = owner.parent or owner
    path = root.dir / "types.py"
    return code.file(root, path) if path.is_file() else None
