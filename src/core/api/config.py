"""Effective configuration and the source of each value."""

from collections.abc import Mapping
from typing import Any

from .types import ConfigError, InstallMode, SecretMissing, Sourced
from ..messages import msg

# Пакеты ядра импортируют core.api.types, поэтому функции core.api импортируют их при вызове.


# local, если .ah/ вписан в .git/info/exclude
def mode() -> InstallMode:  # вывод: признак режима
    """Returns the installation mode."""
    from ..config import current
    from ..refusal import Refusal

    try:
        return "local" if current.project().is_local() else "project"
    except Refusal as refusal:
        raise ConfigError(str(refusal)) from None


# конфиг не проходит схему - ConfigError из .types
def get(key: str) -> Any:
    """Returns the value at a dotted key path."""
    return source(key)["value"]


# конфиг не проходит схему - ConfigError из .types
def source(key: str) -> Sourced:
    """Returns the value and its source."""
    from ..config import current
    from ..refusal import Refusal

    try:
        config = current.valid()
        return config.sourced(key)
    except Refusal as refusal:
        raise ConfigError(str(refusal)) from None


# ядро отдает их только владельцу; обязательного секрета нет - SecretMissing, конфиг не проходит схему - ConfigError
def settings(owner: str) -> Mapping[str, Any]:
    """Returns the effective settings of a module or extension, secrets included."""
    from ..config import current
    from ..refusal import Refusal
    from ..registry import calls

    try:
        config = current.valid()
        values = config.settings(owner)
        entry = config.entry(owner)
    except Refusal as refusal:
        raise ConfigError(str(refusal)) from None
    if entry is None:
        return values
    declared = entry.extension.settings
    caller = calls.caller()
    if caller is not None and caller != owner:
        return {name: value for name, value in values.items() if not declared.get(name, {}).get("secret")}
    for name in config.missing(entry.extension):
        if declared[name].get("secret"):
            key = ".".join((*entry.prefix, name))
            raise SecretMissing(msg("setting_unset_env", key, key, declared[name].get("env")))
        raise ConfigError(msg("setting_required", owner, name))
    return values


# основа ah show config; конфиг не проходит схему - ConfigError
def effective() -> Mapping[str, Sourced]:
    """Returns the whole effective config with sources."""
    from ..config import current
    from ..refusal import Refusal

    try:
        return current.valid().with_workflows().effective()
    except Refusal as refusal:
        raise ConfigError(str(refusal)) from None
