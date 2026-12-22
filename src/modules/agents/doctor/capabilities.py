"""Check that the enabled agents send the hook events gates need."""

from collections.abc import Iterator

from core.api import Finding, config, gates

from ..messages import msg


def check() -> Iterator[Finding]:
    """Names gates that an enabled agent cannot serve."""
    needed = {gate: spec for gate, spec in gates.declared().items() if spec.get("requires")}
    for agent, declaration in config.extensions("agents").items():
        events = declaration.get("capabilities", {}).get("hooks", {}).get("events", {})
        sources = {*events, *declaration.get("actions", [])}
        for gate, spec in needed.items():
            missing = [event for event in spec["requires"] if event not in events]
            if missing and not sources & set(spec.get("fallback", [])):
                yield {"ruleId": "agents/capabilities",
                       "message": {"text": msg("gate_skipped", gate, agent, ", ".join(missing))}}
