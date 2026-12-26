"""cicd.annotate of GitLab CI: findings and the summary in the log of the job."""

import sys
import time

from core.api import ActionResult, Finding
from core.api.types import Empty

from modules.cicd.types import AnnotateIn

_COLORS = {"warning": 33, "note": 36, "none": 36}


# Аннотаций у GitLab нет; stdout занят ответом ah call.
def annotate(i: AnnotateIn) -> ActionResult[Empty]:
    now = int(time.time())
    lines = [f"\x1b[0Ksection_start:{now}:ah_gates\r\x1b[0Kah cicd check", i["summary"], f"\x1b[0Ksection_end:{now}:ah_gates\r\x1b[0K"]
    print("\n".join([*lines, *map(_line, i["findings"])]), file=sys.stderr)
    return {"status": "success", "data": {}}


def _line(finding: Finding) -> str:
    level, place = finding.get("level", "error"), ""
    for location in finding.get("locations", [])[:1]:
        file = location["physicalLocation"]
        line = file.get("region", {}).get("startLine")
        place = f" {file['artifactLocation']['uri']}" + (f":{line}" if line else "")
    return f"\x1b[{_COLORS.get(level, 31)};1m{finding['ruleId']}{place}\x1b[0m {finding['message']['text']}"
