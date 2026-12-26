"""ah show: prints a text of the kit or the config in effect with its sources."""

from ..cli.output import print_parts, value_text
from ..cli.usage import Invocation
from ..config import current
from ..context import texts
from ..lib.refusal import INVALID, Refusal
from ..messages import msg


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
