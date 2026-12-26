"""Apps of the project in a CI job."""

from core.api import config

from .calls import ask


def prepare() -> None:
    """Installs what the apps of the project need."""
    for app in (config.get("stack") or {}).values():
        ask("stack.prepare", {"app": {"dir": app["dir"], "use": app["use"]}, "ci": True}, f"stack.{app['use']}")
