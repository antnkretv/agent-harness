"""Gates of the git module: the size of a PR, its commits and the evidence of a report."""

import json

import pytest

from tests.engine.conftest import EngineProject, agent
from tests.modules.git.conftest import BRANCH


def findings(repo, gate, **params):
    """Lines of findings of one gate."""
    repo.config({"checks": {f"git/{gate}": params}})
    repo.git("commit", "-q", "--allow-empty", "-m", f"chore: Settings\n\nTask-Branch: {repo.here()}", "--", ".ah/config.yaml")
    result = repo.ah("gate", f"git/{gate}")
    assert result.code == (1 if result.lines() else 0), result.err or result.out
    return result.lines()


@pytest.mark.parametrize("message, count", [
    (f"feat: Add notes\n\nNotes are kept.\n\nTask-Branch: {BRANCH}", 0),
    (f"Add notes\n\nTask-Branch: {BRANCH}", 1),
    (f"feat: {'n' * 80}\n\nTask-Branch: {BRANCH}", 1),
    (f"feat: Add notes\n\n{'word ' * 101}\n\nTask-Branch: {BRANCH}", 1),
    ("feat: Add notes", 1),
    ("feat: Part\n\nTask-Branch: feature/8-part", 0),
])
def test_commit_outside_the_format_is_a_finding(task, message, count):
    task.work()
    task.git("commit", "-q", "--allow-empty", "-m", message)
    assert len(findings(task, "commit-format")) == count


@pytest.mark.parametrize("limits, count", [({}, 0), ({"files": 3}, 0), ({"files": 2}, 1), ({"lines": 30}, 1)])
def test_diff_over_a_limit_is_a_finding(task, limits, count):
    task.work("a.txt", "1\n2\n3\n")
    task.write("b.txt", "1\n" * 40)
    assert len(findings(task, "pr-size", **limits)) == count


def test_diff_outside_the_scope_is_a_finding(task):
    scope = ["{src,docs}/**", ".ah/**"]
    task.write("src/a/notes.txt", "note\n")
    assert not findings(task, "evidence-diff", scope=scope)
    task.write("notes.txt", "note\n")
    (task.root / "README.md").unlink()
    found = "\n".join(findings(task, "evidence-diff", scope=scope))
    assert "notes.txt" in found and "README.md" in found and "src/a/notes.txt" not in found


def test_file_of_the_evidence_has_to_be_in_the_diff_of_the_step(project):
    flow = EngineProject(project.root, project.machine)
    flow.workflow("t-flow", {"main": [agent("t-flow.main/work", "git/evidence-diff")]})
    attempt = flow.start()
    flow.write("notes.txt", "note\n")

    def report(path):
        return [{"id": 1, "status": "done", "evidence": [{"kind": "file", "path": path}]}]

    assert flow.report(attempt, requirements=report("README.md")).code == 1
    [rejected] = flow.data("engine/agent.report.rejected")
    assert (rejected["gate"], "README.md" in json.dumps(rejected)) == ("git/evidence-diff", True)
    assert flow.report(flow.attempt(), requirements=report("notes.txt")).code == 0
