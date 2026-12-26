"""Protocol version and cross-module action calls."""

from collections.abc import Mapping
from typing import Any

from .types import ActionResult, ConfigError
from ..lib.refusal import raised_as

PROTOCOL: int = 1
"""Protocol version of a custom code extension."""


# Межмодульный вызов: модули друг друга не импортируют, чужое действие зовут через ядро по объявлению requires или optional.
# вывод: свое расширение с кодом вызывает чужое действие командой ah call; ядро сверяет его так же.

# действие стоит в requires или optional модуля или расширения, от имени которого идет вызов, иначе status error;
# ядро берет первое расширение модуля по конфигу или названное в extension, сверяет вход и выход с типами действия;
# модуль не подключен - status error, для requires - находка core/requires
def call(action: str, input: Mapping[str, Any], extension: str | None = None) -> ActionResult[Any]:
    """Calls action <module>.<action> through the core, of the named extension if the module has several."""
    from ..config import current
    from ..lib.refusal import Refusal
    from ..registry import calls

    try:
        return calls.call(current.valid(), calls.caller(), action, input, extension)
    except Refusal as refusal:
        return {"status": "error", "cause": str(refusal)}


# в requires общее действие не пишут; ответ error одного владельца не мешает остальным; негодный конфиг - ConfigError
# Ключ ответа - id модуля или расширения.
def call_each(action: str, input: Mapping[str, Any]) -> dict[str, ActionResult[Any]]:
    """Calls a common action of every enabled module that declares it."""
    from ..config import current
    from ..registry import calls

    with raised_as(ConfigError):
        config = current.valid()
    return calls.call_each(config, action, input)
