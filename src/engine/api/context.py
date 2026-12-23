"""Step context that the engine assembles for an agent task."""

from core.api.types import ConfigError
from core.lib.refusal import raised_as

from .types import StepContext


# вне запуска - NoRun
def current() -> StepContext:
    """Returns the context of the current run step."""
    raise NotImplementedError


# у проекта без .ah/registry.yaml - None; негодный реестр - ConfigError
def registered() -> set[str] | None:
    """Returns paths and masks the registry of project rules lists."""
    from core.config import current as config

    from ..context import rules

    with raised_as(ConfigError):
        registry = rules.read(config.valid())
    return None if registry is None else {path for _, path in rules.listed(registry)}
