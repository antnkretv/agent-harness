"""ah-run.yml matches triggers."""

from collections.abc import Iterator

from core.api import Finding

from ..events.payload import RUN_FILE
from ..files import project, runs
from ..messages import msg


def check() -> Iterator[Finding]:
    file, text = project.root() / RUN_FILE, runs.text()
    if (file.read_text(encoding="utf-8") if file.exists() else None) != text:
        yield {"ruleId": "cicd.github-actions/run-drift", "message": {"text": msg("github_run_differs")}, "locations": [
            {"physicalLocation": {"artifactLocation": {"uri": RUN_FILE}}}], "properties": {"fix": "ah sync"}}
