"""cicd.get-secrets of GitHub Actions: names of secrets the jobs of ah-run.yml see."""

from core.api import ActionResult
from core.api.types import Empty

from modules.cicd.types import GetSecretsOut

from ..api import client
from ..files import runs


def get_secrets(i: Empty) -> ActionResult[GetSecretsOut]:
    names = {item["name"] for item in client.items("actions/secrets", "secrets")}
    # Организации у личного репозитория нет.
    names |= {item["name"] for item in client.items("actions/organization-secrets", "secrets", optional=True)}
    for environment in {runs.protection(row) for row in runs.triggers().values()} - {None}:
        names |= {item["name"] for item in client.items(f"environments/{environment}/secrets", "secrets")}
    return {"status": "success", "data": {"names": sorted(names)}}
