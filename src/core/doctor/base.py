"""The base branch is known."""

from collections.abc import Iterator

from ..api.types import Finding
from ..checks.shared import finding
from ..config.effective import Config
from ..context import git
from ..lib.refusal import Refusal


def check(config: Config) -> Iterator[Finding]:
    """Names a clone where neither the config nor origin tells the base branch."""
    try:
        git.base_branch(config)
    except Refusal as refusal:
        yield finding("core/base", str(refusal))
