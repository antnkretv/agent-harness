"""Step context that the core assembles for an agent task."""

from collections.abc import Mapping

from .types import ApiError, ConfigError, StepContext, TemplateMissing
from ..messages import msg
from ..refusal import raised_as


# вне запуска - NoRun
def current() -> StepContext:
    """Returns the context of the current run step."""
    raise NotImplementedError


# вместе с незакоммиченными и неотслеживаемыми
def diff(base: str | None = None) -> list[str]:
    """Returns files changed since the branch point with the base."""
    from ..config import current
    from ..context import git

    with raised_as(ConfigError):
        base = base or git.base_branch(current.valid())
    with raised_as(ApiError):
        workdir = current.project().workdir
        return git.changed(workdir, git.branch_point(workdir, base))


# name - <владелец>/<имя>; порядок поиска: проект, методология, расширение, модуль, workflow, ядро; нет - TemplateMissing
def render(name: str, values: Mapping[str, str]) -> str:
    """Renders a template with ${Name} substitution."""
    from ..config import current
    from ..context import texts

    with raised_as(ConfigError):
        parts = texts.find(current.valid(), "template", name)
    if not parts:
        raise TemplateMissing(msg("text_unknown", "template", name))
    return texts.substitute(texts.joined(parts), values)
