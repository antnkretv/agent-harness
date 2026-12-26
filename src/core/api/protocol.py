"""Protocol version and cross-module action calls."""

from collections.abc import Mapping
from typing import Any

from .types import ActionResult

PROTOCOL: int = 1
"""Protocol version of a custom code extension."""


# Межмодульный вызов: модули друг друга не импортируют, чужое действие зовут через ядро по объявлению requires или optional.
# вывод: свое расширение с кодом вызывает чужое действие командой ah call; ядро сверяет его так же.

# действие стоит в requires или optional модуля или расширения, от имени которого идет вызов, иначе status error;
# ядро берет расширение модуля по конфигу, сверяет вход и выход с типами действия;
# модуль не подключен - status error, для requires - находка core/requires
def call(action: str, input: Mapping[str, Any]) -> ActionResult[Any]:
    """Calls action <module>.<action> of another module through the core."""
    raise NotImplementedError


# в requires общее действие не пишут; ответ error одного владельца не мешает остальным; негодный конфиг - ConfigError
# Ключ ответа - id модуля или расширения.
def call_each(action: str, input: Mapping[str, Any]) -> dict[str, ActionResult[Any]]:
    """Calls a common action of every enabled module that declares it."""
    raise NotImplementedError
