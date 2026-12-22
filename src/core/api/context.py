"""Step context that the core assembles for an agent task."""

from collections.abc import Mapping

from .types import StepContext
from ..messages import msg


# вне запуска - NoRun
def current() -> StepContext:
    """Returns the context of the current run step."""
    raise NotImplementedError


# вместе с незакоммиченными и неотслеживаемыми
def diff(base: str | None = None) -> list[str]:
    """Returns files changed since the branch point with the base."""
    from ..config import current
    from ..context import git
    from ..names import BASE
    from ..refusal import Refusal
    from .types import ApiError
    from .config import get

    try:
        workdir = current.project().workdir
        return git.changed(workdir, git.branch_point(workdir, base or get(BASE) or git.default_branch(workdir)))
    except Refusal as refusal:
        raise ApiError(str(refusal)) from None


# name - <владелец>/<имя>; порядок поиска: проект, методология, расширение, модуль, workflow, ядро; нет - TemplateMissing
def render(name: str, values: Mapping[str, str]) -> str:
    """Renders a template with ${Name} substitution."""
    from ..config import current
    from ..context import texts
    from ..refusal import Refusal
    from .types import ConfigError, TemplateMissing

    try:
        parts = texts.find(current.valid(), "template", name)
    except Refusal as refusal:
        raise ConfigError(str(refusal)) from None
    if not parts:
        raise TemplateMissing(msg("template_unknown", name))
    return texts.substitute(texts.joined(parts), values)
