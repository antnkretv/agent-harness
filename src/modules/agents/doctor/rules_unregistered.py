"""Rules and skills in directories the selected agents read are in the registry."""

from collections.abc import Iterator
from pathlib import PurePosixPath

from core.api import Finding, config, context
from engine.api import context as run_context

from ..messages import msg

_OWN_PREFIX = "ah-"
"""Prefix of files the kit itself puts into agent directories."""


def check() -> Iterator[Finding]:
    """Names files outside of the registry; a project without a registry has none to compare with."""
    listed = run_context.registered()
    if listed is None:
        return
    for path in context.files(_masks()):
        own = any(part.startswith(_OWN_PREFIX) for part in PurePosixPath(path).parts[-2:])
        if path not in listed and not own:
            yield {"ruleId": "agents/rules-unregistered", "message": {"text": msg("rule_unregistered")},
                   "locations": [{"physicalLocation": {"artifactLocation": {"uri": path}}}]}


def _masks() -> Iterator[str]:
    """Globs of rules and skills in directories the enabled agents read."""
    for declaration in config.extensions("agents").values():
        capabilities = declaration.get("capabilities", {})
        dirs, formats = capabilities.get("dirs", {}), capabilities.get("formats", {})
        rule, skill = formats.get("rule", {}).get("file"), formats.get("skill", {}).get("file")
        shared = [".agents/"] if dirs.get("readsAgentsDir") else []
        if rule:
            yield from (f"{root}rules/**/{rule}" for root in [*shared, *filter(None, [dirs.get("native")])])
        if skill:
            yield from (f"{root}*/{skill}" for root in [*(f"{root}skills/" for root in shared),
                                                       *filter(None, [dirs.get("skills")])])
