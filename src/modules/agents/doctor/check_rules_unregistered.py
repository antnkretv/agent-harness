"""Rules and skills in directories the selected agents read are in the registry."""

from collections.abc import Iterator

from core.api import Finding, config
from engine.api import context as run_context

from ..gates.result import finding
from ..layout import rules
from ..messages import msg


def check() -> Iterator[Finding]:
    """Names files outside of the registry."""
    listed = run_context.registered()
    if listed is None:
        return
    for path in rules.of_project(rules.masks(config.extensions("agents").values())):
        if path not in listed:
            yield finding("agents/rules-unregistered", msg("rule_unregistered"), path)
