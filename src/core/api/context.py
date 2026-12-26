"""Changes of the working copy and project texts."""

from collections.abc import Iterable, Mapping
from typing import Any

from .types import ApiError, ConfigError, TemplateMissing
from ..lib.refusal import raised_as
from ..messages import msg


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


# без файлов, которые git не отслеживает по .gitignore
def files(masks: Iterable[str]) -> list[str]:
    """Returns files of the working copy that match path masks."""
    from ..config import current
    from ..context import git
    from ..context.masks import matching

    with raised_as(ApiError):
        return matching(git.files(current.project().workdir), masks)


# для путей не из files(): удаленные файлы, строки диффа
def matching(paths: Iterable[str], masks: Iterable[str]) -> list[str]:
    """Returns paths that match any of the path masks."""
    from ..context import masks as globs

    with raised_as(ApiError):
        return globs.matching(paths, masks)


# name - <владелец>/<имя>; порядок поиска: проект, расширения, модуль, владелец части, часть; нет - TemplateMissing
# Значение не строка - вид задает core.api.types.Slots
def render(name: str, values: Mapping[str, Any]) -> str:
    """Renders a template with ${Name} substitution."""
    from ..config import current
    from ..context import texts

    with raised_as(ConfigError):
        parts = texts.find(current.valid(), "template", name)
    if not parts:
        raise TemplateMissing(msg("text_unknown", "template", name))
    return texts.substitute(texts.joined(parts), values)
