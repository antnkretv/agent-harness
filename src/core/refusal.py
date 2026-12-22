"""Refusal of a command: one stderr line and an exit code of core/commands.json."""

NOT_CLEAN = 1
INVALID = 2
UNAVAILABLE = 3


class Refusal(Exception):
    """Refusal with its exit code."""

    def __init__(self, code: int, text: str) -> None:
        super().__init__(" ".join(text.split()))
        self.code = code
