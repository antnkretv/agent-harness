"""Changes of the working copy and project texts."""

from collections.abc import Iterable, Mapping
from typing import Any


# вместе с незакоммиченными и неотслеживаемыми
def diff(base: str | None = None) -> list[str]:
    """Returns files changed since the branch point with the base."""
    raise NotImplementedError


# без файлов, которые git не отслеживает по .gitignore
def files(masks: Iterable[str]) -> list[str]:
    """Returns files of the working copy that match path masks."""
    raise NotImplementedError


# name - <владелец>/<имя>; порядок поиска: проект, расширения, модуль, владелец части, часть; нет - TemplateMissing
# Значение не строка - вид задает core.api.types.Slots
def render(name: str, values: Mapping[str, Any]) -> str:
    """Renders a template with ${Name} substitution."""
    raise NotImplementedError
