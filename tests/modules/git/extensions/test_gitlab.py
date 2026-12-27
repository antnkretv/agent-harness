"""git.gitlab: what only GitLab needs."""

import re

import pytest

from tests.modules.git.conftest import BRANCH
from tests.modules.git.extensions.products import HEAD

BODY = "First line\nsecond line\n\n/close\n\n```\na\n/etc/x\n```"


# GitLab склеивает строки абзаца, а строку с косой чертой исполняет как команду.
def test_text_keeps_its_lines_and_runs_no_commands(gitlab):
    gitlab.done("open-change", branch=BRANCH, base="main", title="feat: 7 Notes", slots={"Body": BODY}, draft=True)
    stored = gitlab.server.changes[12]["body"]
    assert "First line  \nsecond line" in stored and "\n/close" not in stored and "```\na\n/etc/x\n```" in stored
    assert gitlab.done("get-change", number=12)["body"].startswith(BODY)


# Команда из текста закрыла бы или влила MR от имени комплекта.
@pytest.mark.parametrize("before", ["```x``` is wrong", "```\n~~~\n```", "````\n```\n````", "    ```", "```\nnot closed",
                                    "- item\n\n  ```\n\nend\n```\n\n```", "<details>\n```\nlog\n\n/merge\n```", "<!--\n```\n-->\n/merge\n```", ">>>\n```\n>>>\n/merge\n```"])
def test_command_after_what_only_looks_like_code_is_not_run(gitlab, before):
    gitlab.done("open-change", branch=BRANCH, base="main", title="feat: 7 Notes", slots={"Body": f"{before}\n/close"}, draft=True)
    assert not re.search("^[ \\t]*/", gitlab.server.changes[12]["body"], re.MULTILINE)


# GitLab удаляет возврат каретки до поиска команд.
def test_carriage_return_does_not_hide_a_command(gitlab):
    gitlab.server.add()
    gitlab.done("comment", number=12, template="reply.post/answer", slots={"answer": "Log\n\r/close", "evidence": []})
    assert "\n/close" not in gitlab.server.comments[0]["body"].replace("\r", "")


def test_paths_and_code_in_a_list_are_not_changed(gitlab):
    text = "<details>\n\n```\n/usr/bin/x -v\n// note\n```\n\n</details>\n\n- Run:\n  ```\n  cd app\n  ls\n  ```\n\nThen:\n\n```\na\nb\n```"
    gitlab.done("open-change", branch=BRANCH, base="main", title="feat: 7 Notes", slots={"Body": text}, draft=True)
    assert gitlab.server.changes[12]["body"].startswith(text)


@pytest.mark.parametrize("before", ["<details>\nlog\n</details>", "```x``` is wrong", "```\n~~~\n```"])
def test_lines_after_html_and_code_stay_apart(gitlab, before):
    text = f"{before}\n\nFirst\nsecond"
    gitlab.done("open-change", branch=BRANCH, base="main", title="feat: 7 Notes", slots={"Body": text}, draft=True)
    assert "First  \nsecond" in gitlab.server.changes[12]["body"]


def test_remark_whose_text_changes_in_storage_is_not_doubled(gitlab):
    gitlab.server.add(draft=False)
    finding = {"ruleId": "review/code", "message": {"text": "Ends with  \nand goes on"}, "locations": [
        {"physicalLocation": {"artifactLocation": {"uri": "notes.txt"}, "region": {"startLine": 3}}}]}
    review = {"number": 12, "headSha": HEAD, "verdict": "changes", "body": "Text", "findings": [finding]}
    gitlab.repeated("submit-review", **review)
    assert len(gitlab.server.threads) == 1


def test_verdict_is_seen_in_approvals(gitlab):
    gitlab.server.add(draft=False)
    review = {"number": 12, "headSha": HEAD, "body": "Text", "findings": []}
    first = gitlab.repeated("submit-review", **review, verdict="approve")["id"]
    assert gitlab.server.approved == {"ah-ci"}
    gitlab.done("submit-review", **review, verdict="changes", after=first)
    assert gitlab.server.approved == set()


# Скрытую заметку GitLab убирает уже со страницы, а вердикт на следующей терять нельзя.
def test_review_after_an_incomplete_page_is_found(gitlab):
    gitlab.server.add(draft=False)
    gitlab.server.unseen = {[gitlab.server.said("dev", "Note") for _ in range(100)][0]["id"]}
    review = {"number": 12, "headSha": HEAD, "verdict": "changes", "body": "Text", "findings": []}
    assert gitlab.done("submit-review", **review)["id"] == gitlab.done("get-review", number=12, headSha=HEAD)["id"]


def test_rebase_is_refused_where_the_project_merges_otherwise(gitlab):
    gitlab.server.add(draft=False)
    assert gitlab.status("merge", number=12, headSha=HEAD, method="rebase") == "error"
    assert gitlab.server.changes[12]["state"] == "open"


# Токен своего сервера ушел бы на gitlab.com.
def test_server_that_is_not_the_one_of_origin_gets_no_request(gitlab):
    gitlab.git("remote", "set-url", "origin", "git@gitlab.example.com:acme/shop.git")
    gitlab.config({"git": {"path": None, "use": "gitlab", "url": gitlab.url}})
    result = gitlab.call("get-change", number=12)
    assert result.code == 3 and "git.url" in result.err and "git.project" in result.err
    assert not gitlab.server.tokens


@pytest.mark.parametrize("origin, config", [
    ("git@gitlab.example.com:acme/shop.git", {"url": "https://gitlab.example.com"}),
    ("http://127.0.0.1:1/acme/shop.git", {"url": "http://127.0.0.1:1"}),
    ("git@gitlab.com:acme/shop.git", {}),
])
def test_setup_writes_the_server_of_origin(gitlab, origin, config):
    gitlab.config({"git": {"path": None, "use": "gitlab"}})
    gitlab.git("remote", "set-url", "origin", origin)
    gitlab.tokens = {}
    assert gitlab.done("init", mode="project", answers={}, detected={"origin": origin})["config"] == config
