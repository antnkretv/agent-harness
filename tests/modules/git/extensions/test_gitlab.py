"""git.gitlab: what only GitLab needs."""

from tests.modules.git.conftest import BRANCH
from tests.modules.git.extensions.products import HEAD

BODY = "First line\nsecond line\n\n/close\n\n```\na\nb\n```"


# GitLab склеивает строки абзаца, а строку с косой чертой исполняет как команду.
def test_text_keeps_its_lines_and_runs_no_commands(gitlab):
    gitlab.done("open-change", branch=BRANCH, base="main", title="feat: 7 Notes", slots={"Body": BODY}, draft=True)
    stored = gitlab.server.changes[12]["body"]
    assert "First line\\\nsecond line" in stored and "\n/close" not in stored and "```\na\nb\n```" in stored
    assert gitlab.done("get-change", number=12)["body"].startswith(BODY)


def test_verdict_is_seen_in_approvals(gitlab):
    gitlab.server.add(draft=False)
    review = {"number": 12, "headSha": HEAD, "body": "Text", "findings": []}
    first = gitlab.repeated("submit-review", **review, verdict="approve")["id"]
    assert gitlab.server.approved == {"ah-ci"}
    gitlab.done("submit-review", **review, verdict="changes", after=first)
    assert gitlab.server.approved == set()


def test_rebase_is_refused_where_the_project_merges_otherwise(gitlab):
    gitlab.server.add(draft=False)
    assert gitlab.status("merge", number=12, headSha=HEAD, method="rebase") == "error"
    assert gitlab.server.changes[12]["state"] == "open"
