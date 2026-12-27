"""Actions of the git contract over a PR, the same on every hosting."""

import pytest

from tests.modules.git.conftest import BRANCH
from tests.modules.git.extensions.products import HEAD, OTHER

TEXT = {"branch": BRANCH, "base": "main", "title": "feat: 7 Notes", "slots": {"Body": "Adds notes"}, "draft": True}


def test_change_is_read_whole_by_number_by_branch_and_by_the_task_branch(hosting):
    server = hosting.server
    server.add(state="closed")
    change = server.add(files=[f"notes{n}.txt" for n in range(130)])
    server.add(head="feature/8-other")
    comment = server.said("dev", "Look")
    thread = server.thread("Lost", "Fixed", resolved=True)
    found = hosting.done("get-change", number=change["number"])
    assert found == {
        "number": 13, "url": "https://hub/13", "state": "open", "draft": True, "labels": ["ah"], "base": "main", "head": BRANCH,
        "headSha": HEAD, "files": change["files"], "body": change["body"], "reviews": [], "issue": "7",
        "comments": [{"id": str(comment["id"]), "author": "dev", "body": "Look"}],
        "threads": [{"id": thread["id"], "resolved": True, "path": "notes.txt", "line": 3, "comments": [
            {"id": str(item["id"]), "author": "ah-ci", "body": item["body"]} for item in thread["comments"]]}]}
    assert hosting.done("get-change", branch=BRANCH) == hosting.done("get-change") == found


def test_open_change_of_a_branch_goes_before_a_later_closed_one(hosting):
    hosting.server.add()
    hosting.server.add(state="merged", merge_sha=OTHER)
    assert hosting.done("get-change", branch=BRANCH)["number"] == 12
    hosting.server.changes[12]["state"] = "closed"
    found = hosting.done("get-change", branch=BRANCH)
    assert (found["number"], found["state"], found["mergeSha"]) == (13, "merged", OTHER)


# Без разницы squash схлопнул бы историю под открытым PR.
def test_absence_of_a_change_differs_from_silence_of_the_hosting(hosting):
    assert hosting.status("get-change", branch=BRANCH) == "failure"
    hosting.server.down = True
    assert hosting.status("get-change", branch=BRANCH) == "error"


@pytest.mark.parametrize("body, issue", [("Refs SHOP-7", "SHOP-7"), ("It fixes #8.", "8"), ("Fix 3 tests, UTF-8", None),
                                         ("It continues, refs #12\n\nCloses #7", "7"), ("Refs #12\n\nCloses SHOP-7", "SHOP-7")])
def test_issue_is_read_from_the_text(hosting, body, issue):
    hosting.server.add(body=body)
    assert hosting.done("get-change", number=12).get("issue") == issue


@pytest.mark.parametrize("given, link, line", [
    ({"issue": "7"}, "Closes", "Closes #7"), ({"issue": "SHOP-7", "link": "Refs"}, "Refs", "Refs SHOP-7"), ({}, "", None)])
def test_change_is_opened_once_with_the_label_and_the_link(hosting, given, link, line):
    result = hosting.answer("open-change", **TEXT, **given)
    [change] = hosting.server.changes.values()
    assert result["data"] == {"number": 12, "url": "https://hub/12", "created": True, "link": link}
    assert result["events"] == [{"type": "git/change.opened", "data": {
        "number": 12, "url": "https://hub/12", "branch": BRANCH, "draft": True}}]
    assert (change["title"], change["base"], change["head"], change["draft"], change["labels"]) == (
        "feat: 7 Notes", "main", BRANCH, True, ["ah"])
    assert change["body"].split("\n\n") == ["Adds notes", *filter(None, [line]), "<!-- agent -->"]


def test_open_change_is_updated(hosting):
    hosting.server.add()
    given = {**TEXT, "title": "feat: 7 More", "base": "develop", "draft": False, "issue": "7", "link": "Refs"}
    result = hosting.answer("open-change", **given)
    assert (result["data"]["created"], result.get("events", [])) == (False, [])
    [change] = hosting.server.changes.values()
    assert (change["title"], change["base"], change["draft"]) == ("feat: 7 More", "develop", True)
    assert "Refs #7" in change["body"]


def test_change_whose_answer_was_lost_is_found_and_gets_its_label(hosting):
    assert hosting.repeated("open-change", **TEXT)["number"] == 12
    assert [change["labels"] for change in hosting.server.changes.values()] == [["ah"]]


# Без метки проверка комплекта в CI пропускает PR: снять ее - решение человека.
def test_label_a_person_removed_stays_removed(hosting):
    hosting.done("open-change", **TEXT)
    hosting.done("label", number=12, add=[], remove=["ah"])
    hosting.done("open-change", **TEXT)
    assert hosting.server.changes[12]["labels"] == []


@pytest.mark.parametrize("state", ["merged", "closed"])
def test_finished_change_named_by_number_is_left_alone(hosting, state):
    hosting.server.add(state=state)
    assert hosting.done("open-change", **TEXT, number=12)["state"] == state
    assert (len(hosting.server.changes), hosting.server.writes) == (1, [])


def test_body_without_slots_has_no_names_of_the_template(hosting):
    hosting.done("open-change", **{**TEXT, "slots": {}})
    assert hosting.server.changes[12]["body"] == "<!-- agent -->"


def test_body_follows_the_template_of_the_project(hosting):
    hosting.write("docs/change.md", "# ${Goal}\n\n${Parts}\n\n${IssueLink} ${IssueKey}\n")
    settings = {**hosting.server.settings, "url": hosting.url, "path": None, "change-body": "docs/change.md"}
    hosting.config({"git": settings})
    hosting.done("open-change", **{**TEXT, "slots": {"Goal": "Keep ${Parts}", "Parts": ["one", "two"]}}, issue="7")
    assert hosting.server.changes[12]["body"] == "# Keep ${Parts}\n\n- one\n- two\n\nCloses #7"


def test_draft_becomes_ready_once(hosting):
    hosting.server.add()
    assert hosting.written("mark-ready", number=12)
    assert not hosting.server.changes[12]["draft"]
    assert not hosting.written("mark-ready", number=12)


def test_closing_leaves_one_comment(hosting):
    hosting.server.add()
    given = {"number": 12, "slots": {"Reason": "Not needed"}}
    hosting.repeated("close-change", **given)
    hosting.done("close-change", **given)
    assert hosting.server.changes[12]["state"] == "closed"
    [comment] = hosting.server.comments
    assert comment["body"] == "Not needed\n\n<!-- agent -->"


def test_change_is_not_closed_without_a_reason(hosting):
    hosting.server.add()
    assert hosting.status("close-change", number=12, slots={}) == "error"
    assert hosting.server.changes[12]["state"] == "open"


def test_merge_names_its_commit_and_repeats_nothing(hosting):
    hosting.server.add(draft=False)
    given = {"number": 12, "headSha": HEAD, "method": "squash"}
    hosting.server.lose = True
    sha = hosting.done("merge", **given)["sha"]
    assert (hosting.server.changes[12]["state"], hosting.server.changes[12]["merge_sha"]) == ("merged", sha)
    result = hosting.answer("merge", **{**given, "headSha": OTHER})
    assert result == {"status": "success", "data": {"sha": sha}, "events": [
        {"type": "git/change.merged", "data": {"number": 12, "sha": sha, "base": "main"}}]}


# failure ведет workflow на вливание базы, error останавливает запуск.
@pytest.mark.parametrize("fields, status", [
    ({"merging": "conflict"}, "failure"), ({"merging": "behind"}, "failure"), ({"sha": OTHER}, "failure"),
    ({"merging": "approval"}, "error"), ({"state": "closed"}, "error")])
def test_refused_merge_tells_what_the_branch_can_fix(hosting, fields, status):
    hosting.server.add(draft=False, **fields)
    assert hosting.status("merge", number=12, headSha=HEAD, method="merge") == status
    assert hosting.server.changes[12]["state"] != "merged"


def test_base_is_changed(hosting):
    hosting.server.add()
    hosting.done("set-base", number=12, base="develop")
    assert hosting.server.changes[12]["base"] == "develop"


def test_labels_that_are_in_place_are_not_written(hosting):
    hosting.server.add()
    given = {"number": 12, "add": ["run-review", "ah"], "remove": ["needs work"]}
    hosting.server.changes[12]["labels"].append("needs work")
    assert hosting.written("label", **given)
    assert hosting.server.changes[12]["labels"] == ["ah", "run-review"]
    assert not hosting.written("label", **given)
