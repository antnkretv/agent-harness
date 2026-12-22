"""Values and files a person writes, checked against TypedDict types."""

from typing import Any

from .types import DataError


# path - от корня рабочей копии; YAML 1.2: on, off, yes и no - строки
def read(path: str) -> Any:
    """Returns the value of a YAML file; a file that cannot be read or parsed raises DataError."""
    from ..config import current
    from ..lib import yaml

    try:
        return yaml.load((current.project().workdir / path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise DataError(str(error)) from None


# словарь с лишним ключом типу не подходит
def problem(value: Any, expected: Any, name: str = "") -> str | None:
    """Returns the first mismatch between a value and a type, prefixed by its key path; None when the value fits."""
    from ..registry.typecheck import problem

    return problem(value, expected, name)
