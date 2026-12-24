"""Step context that the engine assembles for an agent task."""

from core.api.types import ConfigError
from core.lib.refusal import raised_as

from ..messages import msg
from .types import NoRun, StepContext


# вне запуска - NoRun
def current() -> StepContext:
    """Returns the context of the current run step."""
    from ..context.step import given
    from ..run.here import live

    here = live()
    visit, step = here.run.visit, here.run.step
    if visit is None or step is None:
        raise NoRun(msg("no_step", here.run.id))
    if step.uses != "agent":
        raise NoRun(msg("step_not_agent", f"{visit.place}.{step.step}"))
    return given(here, visit, step, step.attempt or "", step.mode)


# у проекта без .ah/registry.yaml - None; негодный реестр - ConfigError
def registered() -> set[str] | None:
    """Returns paths and masks the registry of project rules lists."""
    from core.config import current as config

    from ..context import rules

    with raised_as(ConfigError):
        registry = rules.read(config.valid())
    return None if registry is None else {path for _, path in rules.listed(registry)}
