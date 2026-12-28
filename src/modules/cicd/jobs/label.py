"""Label of the PRs the kit works with."""

from core.api import config

from ..types import JobContext


def labelled(job: JobContext) -> bool:
    """Tells whether the PR of a job has the label of the kit."""
    return config.get("git.label") in job["labels"]
