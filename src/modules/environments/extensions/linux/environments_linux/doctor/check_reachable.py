"""Host answers over SSH with the forced command, sshd and sudo in place."""

from collections.abc import Iterator

from core.api import Finding, config
from core.api.types import ApiError

from ..messages import msg
from ..stand import ssh


def check() -> Iterator[Finding]:
    """Names environments whose host does not tell its status."""
    for name, settings in config.get("environments").items():
        if settings["use"] != "linux":
            continue
        try:
            answer = ssh.ask(name, "stand_status", {})
            text = msg("host_refused", name, answer["output"]) if answer["exitCode"] else None
        except ApiError as error:
            text = str(error)
        if text:
            yield {"ruleId": "environments.linux/reachable", "message": {"text": text}}
