"""cicd.init of GitLab CI: a check for a project without CI, a ready job for one that has it."""

from core.api import ActionResult, Finding, InitIn, InitOut, config
from core.api.types import FileWrite

from ..files import project
from ..messages import msg


def init(i: InitIn) -> ActionResult[InitOut]:
    files: list[FileWrite] = []
    findings: list[Finding] = []
    image = {"image": config.settings("cicd.gitlab-ci")["image"]}
    if not (project.root() / project.FILE).exists():
        files.append({"path": project.FILE, "content": project.filled(project.template("files/.gitlab-ci.yml"), image)})
    elif not project.checked():
        job = project.filled(project.template("snippets/ah-check-step.yml"), image)
        findings.append({"ruleId": "cicd.gitlab-ci/init", "message": {"text": msg("gitlab_check_missing", job)}, "locations": [
            {"physicalLocation": {"artifactLocation": {"uri": project.FILE}}}]})
    return {"status": "success", "data": {"questions": [], "files": files, "findings": findings, "config": {}}}
