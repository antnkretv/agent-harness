"""Values and files a person writes, checked against TypedDict types."""

from typing import Any


# path - от корня рабочей копии; YAML 1.2: on, off, yes и no - строки
# Файл не прочитан или не разобран - DataError.
def read(path: str) -> Any:
    """Returns the value of a YAML file."""
    raise NotImplementedError


# словарь с лишним ключом типу не подходит
def problem(value: Any, expected: Any, name: str = "") -> str | None:
    """Returns the first mismatch between a value and a type, prefixed by its key path."""
    raise NotImplementedError
