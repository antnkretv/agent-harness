"""Protocol version and cross-module action calls."""

from collections.abc import Mapping
from typing import Any

from .types import ActionResult

PROTOCOL: int = 1
"""Protocol version of a custom code extension."""


# Межмодульный вызов: модули друг друга не импортируют, чужое действие зовут через ядро по объявлению requires.
# вывод: свое расширение с кодом вызывает чужое действие командой ah call; ядро сверяет его по requires.

# действие стоит в requires модуля или расширения, от имени которого идет вызов, иначе status error;
# ядро берет расширение модуля по конфигу, сверяет вход со схемой действия и пишет вызов в журнал;
# модуль не подключен - status error, находка core/requires
def call(action: str, input: Mapping[str, Any]) -> ActionResult[Any]:
    """Calls action <module>.<action> of another module through the core."""
    from ..config import current
    from ..refusal import Refusal
    from ..registry import calls

    try:
        return calls.call(current.valid(), calls.caller(), action, input)
    except Refusal as refusal:
        return {"status": "error", "cause": str(refusal)}
