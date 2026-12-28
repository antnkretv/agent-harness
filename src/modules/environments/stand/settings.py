"""Settings of an environment."""

import re
from collections.abc import Mapping
from typing import Any

from core.api import config
from core.api.types import ActionFailure, ApiError

from ..messages import msg
from ..types import DeployMode, Environment


def of(name: str) -> Mapping[str, Any]:
    """Returns the section of an environment that has to exist."""
    found: Mapping[str, Any] | None = config.get("environments").get(name)
    if found is None:
        raise ApiError(msg("environment_unknown", name))
    return found


def environment(name: str, ref: str | None = None) -> Environment:
    """Returns the description of an environment."""
    values = of(name)
    use = f"environments.{values['use']}"
    found: Environment = {"name": name, "use": use, "modes": values["modes"], "url": filled(values.get("url", ""), ref)}
    if "deploy" in values:
        found["deploy"] = values["deploy"]
    if "protection" in values:
        found["protection"] = values["protection"]
    server = config.extensions("environments")[use].get("capabilities", {}).get("server")
    if server:
        found["server"] = server.replace("${name}", name)
    return found


def obstacles(found: Environment, mode: DeployMode) -> ActionFailure | None:
    """Returns the failure that does not let a mode be deployed to an environment."""
    texts = []
    if mode not in found["modes"]:
        texts.append(msg("mode_denied", found["name"], mode))
    if "deploy" not in found:
        texts.append(msg("deploy_unset", found["name"]))
    return failure(*texts) if texts else None


def failure(*texts: str) -> ActionFailure:
    """Returns the failure of a deploy with a finding for each text."""
    return {"status": "failure", "findings": [{"ruleId": "environments/deploy", "message": {"text": text}} for text in texts]}


# Без ветки или тега адреса еще нет: видно сам шаблон.
def filled(template: str, ref: str | None) -> str:
    """Returns a setting with ${Slug} of a branch or a tag."""
    return template if ref is None else template.replace("${Slug}", slug(ref))


def slug(ref: str) -> str:
    """Returns the name of a branch or a tag as a label of a domain name."""
    return re.sub(r"[^a-z0-9]+", "-", ref.lower()).strip("-")[:63].rstrip("-")
