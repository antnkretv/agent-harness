"""Refusal of a command: one stderr line and an exit code of core/commands.json."""

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from ..messages import msg

NOT_CLEAN = 1
INVALID = 2
UNAVAILABLE = 3


class Refusal(Exception):
    """Refusal with its exit code."""

    def __init__(self, code: int, text: str) -> None:
        super().__init__(" ".join(text.split()))
        self.code = code


def damaged(release: Path, file: str, problem: object) -> Refusal:
    """Returns the refusal of a release with an unusable file."""
    return Refusal(UNAVAILABLE, msg("release_damaged", release.name, f"{file}: {problem}", release))


@contextmanager
def raised_as(error: type[Exception]) -> Iterator[None]:
    """Turns a refusal inside into an exception of core.api with the same text."""
    try:
        yield
    except Refusal as refusal:
        raise error(str(refusal)) from None
