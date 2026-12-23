"""ah workflow rules: prints rules and overrides of the registry."""

from core.cli.console.usage import Invocation
from core.config import current
from core.refusal import INVALID, Refusal

from ..context import rules
from ..messages import msg


def run(invocation: Invocation) -> int:
    registry = rules.read(current.valid())
    if registry is None:
        raise Refusal(INVALID, msg("rules_no_registry"))
    for entry in registry.get("rules", []):
        roles = f" roles: {', '.join(entry['roles'])}" if "roles" in entry else ""
        print(f"{entry['id']} {entry['path']} {', '.join(entry['paths'])}{roles}")
    for override in registry.get("overrides", []):
        print(f"{override['id']} override {override['status']}")
    return 0
