"""Every secret setting has a source."""

from collections.abc import Iterator

from ..api.types import Finding
from ..config.effective import Config
from ..install.checks import finding
from ..messages import msg


def check(config: Config) -> Iterator[Finding]:
    """Names required settings without a value; one that is not a secret is a finding of core/config."""
    for entry in config.entries:
        for owner in (entry.extension, entry.extension.module):
            for name in config.missing(owner, entry.prefix):
                key = ".".join((*entry.prefix, name))
                if owner.settings[name].get("secret"):
                    yield finding("core/secrets", msg("setting_unset", key), fix=f"ah config set {key}")
                else:
                    yield finding("core/config", f"{key} {msg('is_required')}")
