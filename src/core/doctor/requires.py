"""Every action in requires of enabled modules and extensions is available."""

from collections.abc import Iterator

from ..api.types import Finding
from ..config.effective import Config
from ..install.checks import finding, owners
from ..messages import msg
from ..registry import calls


def check(config: Config) -> Iterator[Finding]:
    """Names actions whose module is not enabled or has no extension with them."""
    for owner in owners(config):
        for action in owner.data.get("requires", []):
            name, _, short_action = action.partition(".")
            module = config.active(name)
            if module is None:
                yield finding("core/requires", msg("requires_module", owner.id, action, name))
            elif short_action not in module.actions or calls.provider(config, module, short_action) is None:
                yield finding("core/requires", msg("requires_action", owner.id, action))
