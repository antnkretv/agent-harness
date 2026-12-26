"""Step context that the engine assembles for an agent task."""

from .types import StepContext


# вне запуска - NoRun
def current() -> StepContext:
    """Returns the context of the current run step."""
    raise NotImplementedError


# у проекта без .ah/registry.yaml - None; негодный реестр - ConfigError
def registered() -> set[str] | None:
    """Returns paths and masks the registry of project rules lists."""
    raise NotImplementedError
