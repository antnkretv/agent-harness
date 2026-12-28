"""git.github: what only GitHub has."""

import pytest

from tests.modules.git.extensions.products import HEAD


@pytest.fixture
def proxied(github):
    """Cloud session whose proxy lets no GraphQL through."""
    github.server.add()
    github.server.proxy = True
    return github


def test_cloud_session_reads_answers_and_resolves_threads_without_graphql(proxied):
    thread = proxied.server.thread("Lost", "Really")
    [found] = proxied.done("get-change", number=12)["threads"]
    assert [comment["body"] for comment in found["comments"]] == ["Lost", "Really"]
    assert (found["path"], found["line"], found["resolved"]) == ("notes.txt", 3, False)
    answers = [{"thread": found["id"], "body": "Fixed"}]
    proxied.repeated("reply-thread", number=12, answers=answers)
    assert len(thread["comments"]) == 3
    proxied.done("resolve-thread", number=12, thread=found["id"])
    assert thread["resolved"]


def test_cloud_session_makes_a_draft_ready(proxied):
    proxied.done("mark-ready", number=12)
    assert not proxied.server.changes[12]["draft"]


def test_classic_token_needs_the_scope_of_repositories(github):
    github.server.scopes = "read:org"
    assert len(github.finds("token-scopes")) == 1
    for scopes in (None, ""):   # у токена приложения областей нет
        github.server.scopes = scopes
        assert not github.finds("token-scopes")


def test_refused_approval_names_the_setting_of_the_repository(github):
    github.server.add()
    github.server.approval_closed = True
    result = github.call("submit-review", number=12, headSha=HEAD, verdict="approve", body="Good", findings=[])
    assert result.code == 3 and "Allow GitHub Actions to create and approve pull requests" in result.err
