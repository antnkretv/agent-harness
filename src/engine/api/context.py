"""Step context that the engine assembles for an agent task."""

from .types import StepContext


# вне запуска - NoRun
def current() -> StepContext:
    """Returns the context of the current run step."""
    raise NotImplementedError
