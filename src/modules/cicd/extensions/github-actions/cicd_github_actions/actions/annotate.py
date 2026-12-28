"""cicd.annotate of GitHub Actions: annotations of findings and the summary of the step."""

import os
import sys

from core.api import ActionResult, Finding
from core.api.types import Empty

from modules.cicd.types import AnnotateIn

_LEVELS = {"warning": "warning", "note": "notice", "none": "notice"}


# Раннер читает команды и из stderr, а stdout занят ответом ah call.
def annotate(i: AnnotateIn) -> ActionResult[Empty]:
    for finding in i["findings"]:
        print(_command(finding), file=sys.stderr)
    if summary := os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(summary, "a", encoding="utf-8") as out:
            out.write(f"{i['summary']}\n")
    return {"status": "success", "data": {}}


def _command(finding: Finding) -> str:
    fields = {}
    for location in finding.get("locations", [])[:1]:
        place = location["physicalLocation"]
        fields["file"] = place["artifactLocation"]["uri"]
        if "startLine" in place.get("region", {}):
            fields["line"] = str(place["region"]["startLine"])
    fields["title"] = finding["ruleId"]
    shown = ",".join(f"{name}={_escaped(value).replace(':', '%3A').replace(',', '%2C')}" for name, value in fields.items())
    return f"::{_LEVELS.get(finding.get('level', 'error'), 'error')} {shown}::{_escaped(finding['message']['text'])}"


def _escaped(text: str) -> str:
    return text.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
