"""environments.describe: the settings of an environment and whether a mode may be deployed to it."""

from core.api import ActionResult

from ..stand import settings
from ..types import DescribeIn, Environment


def describe(i: DescribeIn) -> ActionResult[Environment]:
    found = settings.environment(i["name"], i.get("ref"))
    if "mode" in i and (refusal := settings.obstacles(found, i["mode"])):
        return refusal
    return {"status": "success", "data": found}
