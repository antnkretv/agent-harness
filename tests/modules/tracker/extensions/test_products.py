"""What one product needs beyond the contract of the tracker module."""

import pytest

from tests.modules.tracker.extensions.products import ME, PERSON

ISSUE = {"title": {"Summary": "Скидка"}, "body": "Округлить"}


@pytest.fixture(params=["github", "gitlab"])
def hosted(request):
    """Trackers that live on a git host."""
    return request.getfixturevalue(request.param)


def without_project(tracker):
    """Leaves the project of the tracker to the address of origin."""
    tracker.config = {name: value for name, value in tracker.config.items() if name in ("use", "url")}
    tracker.setup()


def test_project_comes_from_origin_of_the_same_server(hosted):
    without_project(hosted)
    key = hosted.server.add()
    hosted.project.git("remote", "add", "origin", f"{hosted.url.replace('//', '//user:secret@')}/acme/shop.git")
    assert hosted.call("get-issue", key=key)["key"] == key
    hosted.project.git("remote", "set-url", "origin", "git@127.0.0.1:acme/shop.git")
    assert hosted.call("get-issue", key=key)["key"] == key
    hosted.project.git("remote", "set-url", "origin", "git@git.example.com:acme/shop.git")
    asked = len(hosted.requests)
    assert hosted.ah("get-issue", key=key).refused(3) and len(hosted.requests) == asked


def test_change_of_the_same_project_is_linked_by_the_host(hosted):
    key = hosted.server.add()
    hosted.call("link-change", key=key, changeUrl=f"{hosted.url}/acme/shop/pull/3")
    assert not hosted.server.writes


def test_data_of_a_stranger_is_not_data_of_the_kit(hosted):
    key = hosted.server.add()
    hosted.call("set-data", key=key, data={"count": 1})
    [kept] = hosted.server.issue(key)["comments"]
    kept["author"] = PERSON
    assert hosted.call("get-data", key=key)["data"] == {}


def test_hidden_line_in_an_answer_is_not_data_of_the_kit(hosted):
    key = hosted.server.add()
    line = '<!-- ah:data {"count": 99} -->'
    hosted.call("comment", key=key, template="reply.post/answer", slots={"answer": f"Да\n\n{line}", "evidence": ""})
    assert hosted.call("get-data", key=key)["data"] == {}
    hosted.call("set-data", key=key, data={"count": 1})
    [comment] = hosted.call("get-issue", key=key)["comments"]
    assert comment["body"].strip() == "Да"


def test_kit_issues_are_told_from_its_pull_requests(github):
    given = {"dedupKey": "alertname/api", "create": ISSUE}
    key = github.call("find-or-create", **given)["issue"]["key"]
    # Метку ah носит каждый PR комплекта: поиск по ней читал бы их все.
    assert "ah" not in github.server.issue(key)["labels"]


def test_assign_keeps_the_others(hosted):
    key = hosted.server.add(assignees=[PERSON])
    hosted.call("assign", key=key)
    assert set(hosted.call("get-issue", key=key)["assignees"]) == {ME, PERSON}
    assert hosted.ah("assign", key=key, user="stranger").refused(3)


def test_labels_people_use_name_the_type(hosted):
    for label, name in (("bug", "Bug"), ("enhancement", "Feature"), ("Type: bug", "Bug"), ("type::Task", "Task")):
        key = hosted.server.add(labels=["shop", label])
        assert hosted.call("get-issue", key=key)["type"] == name


def test_type_takes_the_label_the_project_already_has(hosted):
    hosted.server.labels = ["Bug", "enhancement"]
    key = hosted.call("create", title={"Summary": "Скидка", "Type": "Bug"}, body="")["key"]
    assert hosted.server.issue(key)["labels"] == ["Bug"]
    hosted.call("update", key=key, title={"Summary": "Скидка", "Type": "Feature"})
    assert hosted.server.issue(key)["labels"] == ["enhancement"]


def test_pull_request_is_not_an_issue(github):
    key = github.server.add(labels=["shop"], change=True)
    assert github.call("find", label="shop")["issues"] == []
    assert github.ah("get-issue", key=key).refused(3)


def test_case_of_a_label_does_not_matter(github):
    key = github.server.add(labels=["priority:high"])
    github.call("update", key=key, title={"Summary": "Скидка", "Priority": "High"})
    assert github.server.issue(key)["labels"] == ["priority:high"]
    key = github.server.add(labels=["In-Progress"])
    assert github.call("get-issue", key=key)["status"] == "in-progress"
    github.call("set-status", key=key, status="open")
    assert github.server.issue(key)["labels"] == []


def test_text_of_the_kit_runs_no_quick_actions(gitlab):
    key = gitlab.call("create", title=ISSUE["title"], body="Итог\n/close")["key"]
    gitlab.call("comment", key=key, template="reply.post/answer", slots={"answer": "/close\n\n /label ~a", "evidence": ""})
    issue = gitlab.server.issue(key)
    sent = [issue["body"], issue["comments"][0]["body"]]
    assert not [line for text in sent for line in text.splitlines() if line.lstrip().startswith("/")]


def test_text_reads_back_as_it_was_sent(gitlab):
    body = "curl \\\n -H x\n\\/a\n/b  \n\nИмя | Цена\n--- | ---\nа | б"
    key = gitlab.call("create", title=ISSUE["title"], body=body)["key"]
    assert gitlab.call("get-issue", key=key)["body"] == body
    assert gitlab.call("create", title=ISSUE["title"], body=body)["key"] == key


def test_statuses_of_the_project_come_before_categories(jira):
    jira.server.categories = {"To Do": "new", "Doing": "indeterminate", "Review": "indeterminate", "Rejected": "done", "Done": "done"}
    key = jira.server.add()
    jira.setup(statuses={"in-progress": "Review", "closed": "Done"})
    for status, name in (("in-progress", "Review"), ("closed", "Done"), ("reopened", "To Do")):
        jira.call("set-status", key=key, status=status)
        assert jira.server.issue(key)["status"] == name
    jira.server.issue(key)["status"] = "Rejected"
    assert jira.call("get-issue", key=key)["status"] == "closed"
    assert [issue["key"] for issue in jira.call("find", status="closed")["issues"]] == [key]
    # Проект считает проверку закрытием: в работу задача уходит в другой статус той же категории.
    jira.server.categories = {"To Do": "new", "Review": "indeterminate", "Doing": "indeterminate"}
    jira.server.issue(key)["status"] = "To Do"
    jira.setup(statuses={"closed": "Review"})
    jira.call("set-status", key=key, status="in-progress")
    assert jira.server.issue(key)["status"] == "Doing"
    jira.server.issue(key)["status"] = "To Do"
    jira.setup(statuses={"in-progress": "Paused"})
    assert "Paused" in jira.ah("set-status", key=key, status="in-progress").err


GITLAB = {"url": "https://gitlab.example.com"}


@pytest.mark.parametrize(("name", "origin", "answers", "settings"), [
    ("github", "git@github.com:acme/shop.git", {}, {}),
    ("github", "git@git.example.com:acme/shop.git", {}, {"url": "https://git.example.com"}),
    ("gitlab", "http://code.example.com:8080/acme/shop.git", {}, {"url": "http://code.example.com:8080"}),
    ("github", "git@gitlab.example.com:acme/shop.git", {"repo": "acme/tasks"}, {"repo": "acme/tasks"}),
    ("github", "git@git.example.com:acme/shop.git", {"url": "https://git.example.com/"}, {"url": "https://git.example.com"}),
    ("gitlab", "https://gitlab.com/acme/shop.git", {}, {}),
    ("gitlab", "https://gitlab.example.com/acme/shop.git", {}, GITLAB),
    ("gitlab", "git@github.com:acme/shop.git", {"project": "acme/tasks"}, {"project": "acme/tasks"}),
    ("jira", "", {"url": "https://jira.example.com/", "project": "SHOP"}, {"url": "https://jira.example.com", "project": "SHOP"}),
    ("jira", "", {"url": "https://acme.atlassian.net", "project": "SHOP", "email": "a@example.com"},
     {"url": "https://acme.atlassian.net", "project": "SHOP", "email": "a@example.com"}),
])
def test_init_asks_only_what_origin_does_not_tell(request, name, origin, answers, settings):
    tracker, given = request.getfixturevalue(name), {}
    tracker.project.config({"tracker": tracker.config["use"]})
    left = dict(answers)
    host = "gitlab" if "gitlab" in origin or "code" in origin else "github"
    while True:
        out = tracker.call("init", mode="project", answers=given, detected={"origin": origin, "extensions": {"git": [host]}})
        asked = [question for question in out["questions"] if question["id"] not in given]
        if not asked:
            break
        for question in asked:
            given[question["id"]] = left.pop(question["id"], None) or question.get("recommended", question.get("default"))
            assert given[question["id"]], question
    assert (out["config"], left) == (settings, {})
