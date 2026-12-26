"""Who relies on the history of a branch."""

from core.api import call
from core.api.types import ApiError

from . import local


# failure - PR у ветки нет.
def under_review(branch: str) -> bool:
    """Tells whether a branch has an open PR."""
    found = call("git.get-change", {"branch": branch})
    if found["status"] == "error":
        raise ApiError(found["cause"])
    return found["status"] == "success" and found["data"]["state"] == "open"


def held(branch: str, commits: list[str]) -> bool:
    """Tells whether another branch has one of the commits."""
    holders = local.git("for-each-ref", "--format=%(refname)", *(f"--contains={sha}" for sha in commits),
                        "refs/heads", "refs/remotes/origin").split()
    return bool(set(holders) - {f"refs/heads/{branch}", f"refs/remotes/origin/{branch}"})
