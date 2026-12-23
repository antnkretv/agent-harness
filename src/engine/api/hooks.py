"""Answers of the hook rules for the module whose command the hooks call."""

import sys
from collections.abc import Mapping
from typing import Any

from core.api.types import ConfigError


# text - вход хука, как его дал агент; False - хук молчит, и конфиг читать незачем
def concerns(text: str) -> bool:
    """Tells whether the input of a hook can be about a run."""
    from ..journal.machine import concerns

    return concerns(text)


# agent - имя расширения, event и payload - событие и вход хука в формате агента. Ответ - stdout и код выхода для агента.
# None - правила молчат, или такого агента либо события нет. Конфиг с ошибкой - ConfigError, отказ расширения - ApiError
def answer(agent: str, event: str, payload: Mapping[str, Any]) -> tuple[str, int] | None:
    """Returns the answer of the hook rules of the engine, modules and extensions."""
    from core.lib.refusal import raised_as

    from ..run import hooks

    with raised_as(ConfigError):
        return hooks.answer(agent, event, payload, lambda text: print(f"ah: {text}", file=sys.stderr))
