"""Enabled agents send the hook events that gates need and tell their subagents apart."""

from collections.abc import Iterator

from core.api import Finding, config, gates

from ..gates.result import finding
from ..messages import msg


def check() -> Iterator[Finding]:
    """Names gates that an enabled agent cannot serve."""
    declared = gates.declared()
    needed = {gate: spec for gate, spec in declared.items() if spec.get("requires")}
    for agent, declaration in config.extensions("agents").items():
        capabilities = declaration.get("capabilities", {})
        events = capabilities.get("hooks", {}).get("events", {})
        sources = {*events, *declaration.get("actions", [])}
        for gate, spec in needed.items():
            missing = [event for event in spec["requires"] if event not in events]
            if missing and not sources & set(spec.get("fallback", [])):
                yield finding("agents/capabilities", msg("gate_skipped", gate, agent, ", ".join(missing)))
        if "agents/parallel" in declared and not capabilities.get("parallel"):
            yield finding("agents/capabilities", msg("gate_no_parallel", "agents/parallel", agent))
