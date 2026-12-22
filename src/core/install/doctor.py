"""ah doctor: checks of parts, enabled modules and extensions."""

from collections.abc import Iterator
from typing import Any

from ..api.types import ApiError, Finding
from ..config.effective import Config
from ..messages import msg
from ..refusal import Refusal
from ..registry import code
from ..registry.calls import acting_as
from ..registry.declarations import Owner
from ..registry.typecheck import problem
from .checks import CHECKS, WITHOUT_CONFIG, finding, owners


def _core(config: Config) -> Iterator[Finding]:
    for name in config.registry.release.core.data["doctor"]:
        if config.problems and name not in WITHOUT_CONFIG:
            continue
        rule = f"core/{name}"
        try:
            yield from (finding(rule, item) if isinstance(item, str) else item for item in CHECKS[name](config))
        except (ApiError, Refusal) as error:
            yield finding(rule, str(error))


def _of(owner: Owner, *given: Any) -> Iterator[Finding]:
    for name in owner.data.get("doctor", {}):
        rule = f"{owner.id}/{name}"
        try:
            with acting_as(owner.id):
                found = list(code.function(owner, "doctor", name, "check")(*given))
        except (ApiError, Refusal) as error:
            yield finding(rule, str(error))
            continue
        except Exception as error:
            yield finding(rule, msg("doctor_check_failed", code.failure(error)))
            continue
        wrong = problem(found, list[Finding])
        yield from [finding(rule, msg("finding_invalid", wrong))] if wrong else found


def check_all(config: Config) -> list[Finding]:
    """Runs every doctor check; with a broken config only the ones that do not need it."""
    found = list(_core(config))
    if not config.problems:
        for part in config.registry.release.parts.values():
            if part is not config.registry.release.core:
                found += _of(part, config)
    if not config.problems and not config.violations:
        for owner in (*config.sound_owners(), *owners(config)):
            found += _of(owner)
    return found
