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
    for names, required in sorted(_secrets().items()):
        if not {*names} & {*known}:
            found: Finding = {"ruleId": "cicd/secrets", "message": {"text": msg("secret_not_in_ci", " or ".join(names))}}
            if not required:
                found["level"] = "note"
            yield found


# Необязательные секреты одного расширения заменяют друг друга: агенту хватает ключа или токена подписки.
def _secrets() -> dict[tuple[str, ...], bool]:
    """Returns names of secrets that replace each other and whether an extension requires them."""
    found: dict[tuple[str, ...], bool] = {}
    for section in {key.partition(".")[0] for key in config.effective()}:
        for extension in config.extensions(section).values():
            secrets = [setting for setting in extension.get("settings", {}).values() if setting.get("secret")]
            found |= {(setting["env"],): True for setting in secrets if setting.get("required")}
            if optional := tuple(setting["env"] for setting in secrets if not setting.get("required")):
                found.setdefault(optional, False)
    return found
