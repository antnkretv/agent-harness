"""ah config set: writes a setting, a secret one from the input."""

import getpass
import sys

from ...cli.usage import Invocation
from ...config import current, edit
from ...lib.refusal import INVALID, Refusal
from ...messages import msg


def run(invocation: Invocation) -> int:
    config = current.load()
    key, text = invocation.text("key") or "", invocation.text("value")
    secret = edit.secret_setting(config, key)
    if secret is None:
        if text is None:
            unknown = msg("secret_value_missing", key, key)
            raise Refusal(INVALID, config.problems[0] if config.problems else unknown)
        edit.set_value(config, key, text, to_machine=invocation.flag("machine"))
        return 0
    if text is not None or invocation.flag("machine"):
        raise Refusal(INVALID, msg("secret_from_input", key, key))
    value = getpass.getpass(f"{key}: ") if sys.stdin.isatty() else sys.stdin.readline().rstrip("\r\n")
    if not value:
        raise Refusal(INVALID, msg("secret_input_empty", key))
    edit.set_secret(config, secret, value)
    return 0
