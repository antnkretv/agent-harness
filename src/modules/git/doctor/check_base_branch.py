"""Base branch exists on the hosting."""

from collections.abc import Iterator

from core.api import Finding

from ..messages import msg
from ..repo import local


def check() -> Iterator[Finding]:
    """Names a base branch that origin does not have."""
    base = local.known_base()
    if not base:   # об этом говорит core/base
        return
    ref = f"refs/heads/{base}"
    ok, output = local.attempt("ls-remote", "--heads", "origin", ref)
    if not ok:
        yield {"ruleId": "git/base-branch", "message": {"text": msg("origin_unread", output.strip())}}
    elif not any(line.endswith(f"\t{ref}") for line in output.splitlines()):   # рядом стоят предупреждения ssh
        yield {"ruleId": "git/base-branch", "message": {"text": msg("origin_no_base", base, base)}}
