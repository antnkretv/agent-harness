"""Required slots are filled and extension counts are within limits."""

from collections.abc import Iterator

from ..api.types import Finding
from ..config.effective import Config
from ..install.checks import finding
from ..messages import msg


def required_modules(config: Config) -> Iterator[str]:
    """Names required slots without an extension and counts outside of the limits."""
    for module in config.registry.release.modules.values():
        limits = module.data["extensions"]
        count = len(config.of(module.id))
        least = limits["min"] if module.data.get("required") or module.id in config.enabled else 0
        if count < least:
            yield msg("module_needs_extension", module.id, module.id)
        if module.limit is not None and count > module.limit:
            yield msg("module_extension_limit", module.id, count, module.limit)


def check(config: Config) -> Iterator[Finding]:
    """Checks the extensions of every module."""
    yield from (finding("core/required-modules", text) for text in required_modules(config))
