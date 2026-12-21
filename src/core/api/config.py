"""Effective configuration and the source of each value."""

from collections.abc import Mapping
from typing import Any

from .types import InstallMode, Sourced


# local, если .ah/ вписан в .git/info/exclude
def mode() -> InstallMode:  # вывод: признак режима
    """Returns the installation mode."""
    raise NotImplementedError


# конфиг не проходит схему - ConfigError из .types
def get(key: str) -> Any:
    """Returns the value at a dotted key path."""
    raise NotImplementedError


# конфиг не проходит схему - ConfigError из .types
def source(key: str) -> Sourced:
    """Returns the value and its source."""
    raise NotImplementedError


# ядро отдает их только владельцу; обязательного секрета нет - SecretMissing, конфиг не проходит схему - ConfigError
def settings(owner: str) -> Mapping[str, Any]:
    """Returns the effective settings of a module or extension, secrets included."""
    raise NotImplementedError


# основа ah show config; конфиг не проходит схему - ConfigError
def effective() -> Mapping[str, Sourced]:
    """Returns the whole effective config with sources."""
    raise NotImplementedError
