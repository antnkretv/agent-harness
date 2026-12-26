"""cicd.get-secrets of GitLab CI: names of variables of the project."""

from core.api import ActionResult
from core.api.types import Empty

from modules.cicd.types import GetSecretsOut

from ..api import client


def get_secrets(i: Empty) -> ActionResult[GetSecretsOut]:
    return {"status": "success", "data": {"names": sorted({item["key"] for item in client.items("variables")})}}
