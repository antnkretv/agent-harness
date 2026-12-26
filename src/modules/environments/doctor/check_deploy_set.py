"""Environments of deploy triggers set the deploy field."""

from collections.abc import Iterator, Mapping
from typing import Any

from core.api import Finding, config
from engine.api import workflows

from ..messages import msg


def check() -> Iterator[Finding]:
    """Names rows of triggers whose environment cannot be deployed to."""
    environments, declared = config.get("environments"), workflows.declared()
    named = {workflow["alias"]: workflow for workflow in declared.values() if "alias" in workflow} | declared
    for row, trigger in (config.get("cicd.triggers") or {}).items():
        name = trigger.get("environment")
        if name and "deploy" not in environments.get(name, {}) and _deploys(trigger, named.get(trigger.get("workflow", row), {})):
            yield {"ruleId": "environments/deploy-set", "message": {"text": msg("trigger_deploy_unset", row, name, name)}}


# Другие workflow окружение только читают.
def _deploys(trigger: Mapping[str, Any], workflow: Mapping[str, Any]) -> bool:
    """Tells whether a row runs a deploy stage."""
    # Место этапа может носить другое имя: stage строки называет место, skip - место или этап.
    places = [place["id"] for place in workflow.get("stages", []) if place.get("stage", place["id"]) == "deploy"]
    skipped = trigger.get("skip", [])
    return "deploy" not in skipped and any(place not in skipped and trigger.get("stage", place) == place for place in places)
