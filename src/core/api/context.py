"""Step context that the core assembles for an agent task."""

from collections.abc import Mapping

from .types import StepContext


# вне запуска - NoRun
def current() -> StepContext:
    """Returns the context of the current run step."""
    raise NotImplementedError


# вместе с незакоммиченными и неотслеживаемыми
def diff(base: str | None = None) -> list[str]:
    """Returns files changed since the branch point with the base."""
    raise NotImplementedError


# name - <владелец>/<имя>; порядок поиска: проект, методология, расширение, модуль, workflow, ядро; нет - TemplateMissing
def render(name: str, values: Mapping[str, str]) -> str:
    """Renders a template with ${Name} substitution."""
    raise NotImplementedError
