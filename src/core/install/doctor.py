"""ah doctor: checks of parts, enabled modules and extensions, found as files <code>/doctor/<name>.py of an owner."""

from collections.abc import Iterator
from typing import Any

from ..api.types import ApiError, Finding
from ..config.effective import Config
from ..lib.refusal import Refusal
from ..messages import msg
from ..registry import code
from ..registry.calls import acting_as
from ..registry.declarations import Owner
from ..registry.typecheck import problem
from .checks import finding, owners


def check_all(config: Config) -> list[Finding]:
    """Runs every doctor check; with a broken config only the ones of parts that do not need it."""
    found = [item for part in config.registry.release.parts.values()
             for item in _of(part, config, valid=not config.problems)]
    if not config.problems and not config.violations:
        for owner in (*config.sound_owners(), *owners(config)):
            found += _of(owner)
    return found


def _of(owner: Owner, *given: Any, valid: bool = True) -> Iterator[Finding]:
    """Runs checks of an owner; without a valid config only files with NEEDS_VALID_CONFIG = False."""
    for path in sorted((owner.code / "doctor").glob("[!_]*.py")):
        rule = f"{owner.id}/{path.stem.replace('_', '-')}"
        try:
            with acting_as(owner.id):
                module = code.file(owner, path)
                if not valid and getattr(module, "NEEDS_VALID_CONFIG", True):
                    continue
                found = list(module.check(*given))
        except (ApiError, Refusal) as error:
            yield finding(rule, str(error))
            continue
        except Exception as error:
            yield finding(rule, msg("doctor_check_failed", code.failure(error)))
            continue
        wrong = problem(found, list[Finding])
        yield from [finding(rule, msg("finding_invalid", wrong))] if wrong else found
