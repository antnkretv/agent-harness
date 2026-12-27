"""cicd.init of GitHub Actions: a check for a project without CI, a ready step for one that has it."""

from core.api import ActionResult, Finding, InitIn, InitOut, config, context
from core.api.types import FileWrite

from ..events.payload import RUN_FILE
from ..files import project
from ..messages import msg


def init(i: InitIn) -> ActionResult[InitOut]:
    files: list[FileWrite] = []
    findings: list[Finding] = []
    own = [file for file in context.files(project.MASKS) if file not in (project.CHECK_FILE, RUN_FILE)]
    if not own:
        runs_on = config.settings("cicd.github-actions")["runsOn"]
        files.append({"path": project.CHECK_FILE, "content": project.filled(project.template("files/ah-check.yml"), {"runsOn": runs_on})})
    elif not project.checked():
        step = project.filled(project.template("snippets/ah-check-step.yml"), {})
        findings.append({"ruleId": "cicd.github-actions/init", "message": {"text": msg("github_check_missing", step)}, "locations": [
            {"physicalLocation": {"artifactLocation": {"uri": _checking(own)}}}]})
    return {"status": "success", "data": {"questions": [], "files": files, "findings": findings, "config": {}}}


def _checking(files: list[str]) -> str:
    """Returns the workflow that checks PRs, any one without it."""
    return next((file for file, text in project.texts(files).items() if "pull_request" in text), files[0])
