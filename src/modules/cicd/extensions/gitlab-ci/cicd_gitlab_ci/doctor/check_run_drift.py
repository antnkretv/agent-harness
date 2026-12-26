""".gitlab/ci/ah-run.yml matches triggers."""

from collections.abc import Iterator

from core.api import Finding

from ..files import project, runs
from ..messages import msg


def check() -> Iterator[Finding]:
    file, text = project.root() / runs.RUN_FILE, runs.text()
    if (file.read_text(encoding="utf-8") if file.exists() else None) != text:
        yield {"ruleId": "cicd.gitlab-ci/run-drift", "message": {"text": msg("gitlab_run_differs")}, "locations": [
            {"physicalLocation": {"artifactLocation": {"uri": runs.RUN_FILE}}}], "properties": {"fix": "ah sync"}}
