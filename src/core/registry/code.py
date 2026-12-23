"""Import of owner code: parts and modules by name, other owners by file path."""

import importlib
import importlib.util
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

from .declarations import Extension, Owner
from ..messages import msg


def _by_path(name: str, file: Path, package: Path | None = None) -> ModuleType:
    loaded = sys.modules.get(name)
    if loaded is not None and loaded.__file__ == str(file):
        return loaded
    spec = importlib.util.spec_from_file_location(
        name, file, submodule_search_locations=[str(package)] if package else None)
    if spec is None or spec.loader is None:
        raise ImportError(msg("not_python", file))
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    try:
        spec.loader.exec_module(module)
    except BaseException:
        del sys.modules[name]
        raise
    return module


def package(extension: Extension) -> ModuleType:
    """Imports the package of a built-in extension without its directory in sys.path."""
    return _by_path(extension.package, extension.code / "__init__.py", extension.code)


def _shared(owner: Owner) -> None:
    """Imports the package an owner of a part keeps the code of its files in, so they find it by name."""
    root = owner.parent or owner
    name = root.id.replace("-", "_")
    if (root.dir / name / "__init__.py").is_file():
        _by_path(name, root.dir / name / "__init__.py", root.dir / name)


def file(owner: Owner, path: Path) -> ModuleType:
    """Imports a Python file of an owner."""
    if not path.is_file():
        raise FileNotFoundError(msg("file_missing", path))
    if owner.kind == "extension" and path.is_relative_to(owner.code) and (owner.code / "__init__.py").is_file():
        assert isinstance(owner, Extension)
        package(owner)
        return importlib.import_module(".".join((owner.package, *path.relative_to(owner.code).with_suffix("").parts)))
    if owner.kind in ("part", "module"):
        prefix = ("modules", owner.id) if owner.kind == "module" else (owner.id,)
        return importlib.import_module(".".join((*prefix, *path.relative_to(owner.dir).with_suffix("").parts)))
    _shared(owner)
    return _by_path(f"_ah_{owner.kind}_{owner.id}_{'_'.join(path.relative_to(owner.dir).with_suffix('').parts)}", path)


def function(owner: Owner, directory: str, name: str, attribute: str) -> Any:
    """Returns a function from <code>/<directory>/<name>.py of an owner."""
    path = owner.code / directory / f"{name.replace('-', '_')}.py"
    return getattr(file(owner, path), attribute)


def failure(error: Exception) -> str:
    """Returns the cause of a failure in owner code, which may raise anything."""
    return ": ".join(filter(None, (type(error).__name__, str(error))))
