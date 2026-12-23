"""ah show: prints a text of the kit or the config in effect with its sources."""

from ..config import current
from ..context import texts
from ..messages import msg
from ..refusal import INVALID, Refusal
from .console.output import print_parts, value_text
from .console.usage import Invocation


def run(invocation: Invocation) -> int:
    kind, name = invocation.text("kind") or "", invocation.text("id")
    if kind == "config":
        if name:
            raise Refusal(INVALID, msg("show_takes_no_id", kind))
        _show_config()
        return 0
    if not name:
        raise Refusal(INVALID, msg("show_needs_id", kind))
    config = current.valid()
    parts = texts.find(config, kind, name)
    if not parts:
        raise Refusal(INVALID, msg("text_unknown", kind, name))
    print_parts(config, parts)
    return 0


def _show_config() -> None:
    config = current.valid().with_owners()
    for key, sourced in config.effective().items():
        print(f"{key} {value_text(sourced['value'])} {sourced['source']}")
