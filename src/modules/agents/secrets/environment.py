"""Environment of the CLI of an agent."""

import os

from core.api import config


def without_git_secrets() -> dict[str, str]:
    """Returns the environment without the secrets of git extensions."""
    secrets = {setting.get("env") for declared in config.extensions("git").values()
               for setting in declared.get("settings", {}).values() if setting.get("secret")}
    return {name: value for name, value in os.environ.items() if name not in secrets}
