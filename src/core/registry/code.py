"""Import of owner code: parts and modules by name, other owners from a package the loader makes of their directory."""

import importlib
import importlib.util
import re
import sys
from importlib.machinery import ModuleSpec
from pathlib import Path
from types import ModuleType
from typing import Any

from ..config import machine
from .declarations import Extension, Owner
from ..messages import msg


def package(extension: Extension) -> ModuleType:
    """Imports the package of a built-in extension without its directory in sys.path."""
    name, file = extension.package, extension.code / "__init__.py"
    loaded = sys.modules.get(name)
    if loaded is not None and loaded.__file__ == str(file):
        return loaded
    spec = importlib.util.spec_from_file_location(name, file, submodule_search_locations=[str(extension.code)])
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


def file(owner: Owner, path: Path) -> ModuleType:
    """Imports a Python file of an owner."""
    if not path.is_file():
        raise FileNotFoundError(msg("file_missing", path))
    # Файл рядом с кодом проекта попал бы в его коммит. Импорт бывает и внутри функции, поэтому запись не возвращается.
    if not path.is_relative_to(machine.RELEASE):
        sys.dont_write_bytecode = True
    if owner.kind == "extension" and path.is_relative_to(owner.code) and (owner.code / "__init__.py").is_file():
        assert isinstance(owner, Extension)
        package(owner)
        return importlib.import_module(".".join((owner.package, *path.relative_to(owner.code).with_suffix("").parts)))
    if owner.kind in ("part", "module"):
        prefix = ("modules", owner.id) if owner.kind == "module" else (owner.id,)
        return importlib.import_module(".".join((*prefix, *path.relative_to(owner.dir).with_suffix("").parts)))
    return importlib.import_module(".".join((_root(owner), *path.relative_to(owner.dir).with_suffix("").parts)))


def function(owner: Owner, directory: str, name: str, attribute: str) -> Any:
    """Returns a function from <code>/<directory>/<name>.py of an owner."""
    path = owner.code / directory / f"{name.replace('-', '_')}.py"
    return getattr(file(owner, path), attribute)


def failure(error: Exception) -> str:
    """Returns the cause of a failure in owner code, which may raise anything."""
    return ": ".join(filter(None, (type(error).__name__, str(error))))


# Часть лежит в пакете целого, на два каталога глубже.
def _root(owner: Owner) -> str:
    """Returns the package of an owner."""
    root = owner.parent or owner
    name = f"_ah_{root.kind}_{re.sub(r'[.-]', '_', root.id)}"
    _package(name, root.dir)
    if owner is root:
        return name
    place = owner.dir.parts[-2:]
    if owner.dir != root.dir.joinpath(*place):   # часть лежит в проекте, а ее владелец - в выпуске
        importlib.import_module(f"{name}.{place[0]}")
        _package(".".join((name, *place)), owner.dir)
    return ".".join((name, *place))


def _package(name: str, directory: Path) -> None:
    """Makes a directory without __init__.py a package of this name, so its files import each other relatively."""
    loaded = sys.modules.get(name)
    if loaded is not None and list(loaded.__path__) == [str(directory)]:
        return
    for known in [known for known in sys.modules if known == name or known.startswith(f"{name}.")]:
        del sys.modules[known]
    spec = ModuleSpec(name, None, is_package=True)
    spec.submodule_search_locations = [str(directory)]
    sys.modules[name] = importlib.util.module_from_spec(spec)
