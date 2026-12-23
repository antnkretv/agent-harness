"""Full output of the commands a run executes."""

from ..api.types import NoRun
from .here import live


def keep(text: str) -> None:
    """Stores a long output in the journal of the current run, if there is one."""
    try:
        here = live()
    except NoRun:
        return
    here.keep(text)
