"""Gates of the git module: the size of a PR, its commits and the evidence of a report."""

import json

import pytest

from tests.engine.conftest import EngineProject, agent
from tests.modules.git.conftest import BRANCH, COMMIT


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
    ("feat: Part\n\nTask-Branch: part", 1),
    ("chore(release): 1.2.0\n\nTask-Branch: release/1.2.0", 0),
])
def test_commit_outside_the_format_is_a_finding(task, message, count):
    task.work()
    task.git("commit", "-q", "--allow-empty", "-m", message)
    assert len(findings(task, "commit-format")) == count


@pytest.mark.parametrize("title, count", [("chore(release): 1.3.0", 0), ("Release 1.3.0", 1)])
@pytest.mark.parametrize("branch", ["release/1.3.0", "back-merge/v1.3.0"])
def test_change_of_a_release_answers_for_its_own_commits(repo, branch, title, count):
    repo.git("switch", "-qc", branch)
    repo.git("commit", "-q", "--allow-empty", "-m", "Fix by hand")
    repo.git("commit", "-q", "--allow-empty", "-m", f"{title}\n\nTask-Branch: release/1.3.0")
    assert len(findings(repo, "commit-format")) == count
    # Задание CI стоит на слиянии базы и головы PR, ветки у копии нет.
    repo.git("push", "-q", "origin", branch)
    repo.git("switch", "-q", "--detach", "main")
    repo.git("merge", "-q", "--no-ff", "-m", "Merge", branch)
    assert len(repo.ah("gate", "git/commit-format").lines()) == count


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


FORM = """  common: [commit]
  message: {type: map, items: {title: string, slots: map}}
  squash: {type: map}"""


@pytest.fixture
def reported(project):
    """Hands in reports of a step: the exit of the command and what the gate git/commit-fields says."""
    flow = EngineProject(project.root, project.machine)
    step = agent("t-flow.main/work", {"gate": "git/commit-fields", "params": {"issue": "7"}})
    flow.workflow("t-flow", {"main": [step]}, commit=False)
    flow.contract("t-flow.main/work", FORM)
    flow.commit("flow")
    flow.start()

    def report(message=None, squash=None, **fields):
        data = {"message": {"title": "feat: Add notes", "slots": {"Body": "Notes are kept."}} if message is None else message, "squash": COMMIT if squash is None else squash}
        code = flow.report(flow.attempt(), data=data, **fields).code
        return code, flow.data("engine/agent.report.rejected")[-1]["message"] if code else ""

    report.flow = flow
    return report


@pytest.mark.parametrize("fields, word", [
    ({**COMMIT, "type": "feature"}, "commit-types"),
    ({**COMMIT, "summary": "n" * 65}, "73"),   # с ключом задачи
    ({**COMMIT, "breaking": ""}, "breaking"),
    ({}, "summary"),
])
def test_report_with_wrong_commit_fields_is_rejected(reported, fields, word):
    reported.flow.write("notes.txt", "note\n")
    code, said = reported(commit=fields)
    assert (code, "git/commit-fields" in said, word in said) == (1, True, True)
    code, said = reported(commit=COMMIT, squash=fields)
    assert (code, word in said) == (1, True)
    assert reported(commit=COMMIT)[0] == 0


def test_text_of_the_change_is_judged_before_the_change_opens(reported):
    said = reported(message={"title": "Add notes"})[1]
    assert "message.title" in said and "slots is required" in said
    assert "title is required" in reported(message={})[1]
    assert "title is empty" in reported(message={"title": "", "slots": {"Body": "Notes are kept."}})[1]
    assert reported()[0] == 0


# Незнакомый слот в текст не попадает, и PR открылся бы без описания.
@pytest.mark.parametrize("slots", [{"Summary": "Notes are kept."}, {}, {"Body": " "}, {"Body": "Notes are kept.", "Summary": "Notes"}])
def test_slots_have_to_be_those_of_the_template(reported, slots):
    code, said = reported(message={"title": "feat: Add notes", "slots": slots})
    assert (code, "git/commit-fields" in said, "Body" in said) == (1, True, True)


def test_names_of_slots_come_from_the_template_of_the_project(reported):
    reported.flow.write("change.md", "${What}\n\n${Why}\n\n${IssueLink} ${IssueKey}\n\n${Signature}\n")
    reported.flow.config({"git": {"change-body": "change.md"}})
    reported.flow.commit("template")
    said = reported(message={"title": "feat: Add notes", "slots": {"Body": "Notes are kept."}})[1]
    assert "What, Why" in said and "IssueLink" not in said
    assert reported(message={"title": "feat: Add notes", "slots": {"What": "Notes are kept."}})[0] == 0


def test_open_merge_needs_commit_fields_without_other_changes(reported):
    flow = reported.flow
    flow.git("switch", "-qc", "side")
    flow.commit("side")
    flow.git("switch", "-q", "-")
    flow.git("merge", "-q", "--no-ff", "--no-commit", "side")
    assert not flow.git("status", "--porcelain").strip()
    assert reported()[0] == 1
    assert reported(commit=COMMIT)[0] == 0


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
