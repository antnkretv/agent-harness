"""Secrets named in the config exist in CI."""

from collections.abc import Iterator

from core.api import Finding, config
from core.api.types import ApiError

from ..jobs import rows
from ..jobs.calls import ask
from ..messages import msg


def check() -> Iterator[Finding]:
    """Names secrets of enabled extensions that CI does not have."""
    if not rows.triggers():   # без строк CI секретов не получает
        return
    try:
        known = ask("cicd.get-secrets", {})["names"]
    except ApiError as error:
        yield {"ruleId": "cicd/secrets", "message": {"text": str(error)}}
        return
    for name, required in sorted(_secrets().items()):
        if name not in known:
            found: Finding = {"ruleId": "cicd/secrets", "message": {"text": msg("secret_not_in_ci", name)}}
            if not required:
                found["level"] = "note"
            yield found


def _secrets() -> dict[str, bool]:
    """Returns names of secrets and whether an extension requires them."""
    found: dict[str, bool] = {}
    for section in {key.partition(".")[0] for key in config.effective()}:
        for extension in config.extensions(section).values():
            for setting in extension.get("settings", {}).values():
                if setting.get("secret"):
                    found[setting["env"]] = found.get(setting["env"], False) or setting.get("required", False)
    return found
