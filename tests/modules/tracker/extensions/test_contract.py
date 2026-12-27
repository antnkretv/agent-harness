"""Contract of the tracker module on every built-in extension."""

import pytest

from tests.modules.tracker.extensions.products import ME, PERSON, Jira

ISSUE = {"title": {"Summary": "Скидка", "Type": "Bug", "Priority": "High", "Area": "Billing"}, "body": "Округлить"}
KEY = "alertname/api/<b>-->"


def comments(tracker, key):
    return tracker.call("get-issue", key=key)["comments"]


def test_created_issue_reads_back_with_the_title_of_the_template(tracker):
    tracker.setup(title="[${Type}] ${Area}: ${Summary} (${Priority})")
    made = tracker.call("create", **ISSUE, labels=["shop"])
    issue = tracker.call("get-issue", key=made["key"])
    assert (issue["title"], issue["body"]) == ("[Bug] Billing: Скидка (High)", "Округлить")
    assert (issue["type"], issue["priority"], issue["area"], issue["status"]) == ("Bug", "High", "Billing", "open")
    assert "shop" in issue["labels"] and issue["url"] == made["url"] and issue["key"] in issue["url"]
    plain = tracker.call("create", title={"Summary": "Скидка"}, body="")
    assert tracker.call("get-issue", key=plain["key"])["title"] == "Скидка"


def test_repeat_of_a_lost_creation_returns_the_same_issue(tracker):
    first = tracker.interrupted("create", **ISSUE)
    assert [tracker.server.key(issue) for issue in tracker.server.issues] == [first["key"]]
    tracker.call("set-status", key=first["key"], status="closed")
    assert tracker.call("create", **ISSUE)["key"] != first["key"]


def test_issue_that_does_not_exist_is_an_error(tracker):
    assert tracker.call("get-issue", key=tracker.server.add())["title"] == "Discount"
    for key in ("SHOP-7", "7", "7/comments"):
        assert tracker.ah("get-issue", key=key).refused(3)


def test_find_reads_all_pages_and_narrows_by_every_filter(tracker):
    made = [tracker.server.add(f"Скидка {number}", labels=["shop"]) for number in range(101)]
    tracker.server.add("Скидка")
    done = tracker.server.add("Возврат", labels=["shop"], status="Done")
    keys = [issue["key"] for issue in tracker.call("find", label="shop", status="open")["issues"]]
    assert sorted(keys) == sorted(made)
    assert [issue["key"] for issue in tracker.call("find", label="shop", status="closed")["issues"]] == [done]
    assert [issue["key"] for issue in tracker.call("find", label="shop", text="Возврат")["issues"]] == [done]


def test_update_changes_only_what_it_is_given(tracker):
    key = tracker.call("create", **ISSUE, labels=["shop"])["key"]
    tracker.call("update", key=key, body="Округлить вниз")
    issue = tracker.call("get-issue", key=key)
    assert (issue["title"], issue["body"], issue["type"]) == ("Скидка", "Округлить вниз", "Bug")
    tracker.call("update", key=key, title={"Summary": "Цена", "Type": "Feature"}, labels=["price"])
    issue = tracker.call("get-issue", key=key)
    assert (issue["title"], issue["body"], issue["type"], issue["area"]) == ("Цена", "Округлить вниз", "Feature", "Billing")
    assert "price" in issue["labels"] and "shop" not in issue["labels"]


def test_one_issue_per_key_which_is_reopened(tracker):
    given = {"dedupKey": KEY, "create": {**ISSUE, "labels": ["shop"]}}
    made = tracker.interrupted("find-or-create", **given)
    key = made["issue"]["key"]
    assert len(tracker.server.issues) == 1
    assert tracker.call("get-issue", key=key)["body"] == "Округлить"
    # Правка текста и меток не отвязывает задачу от ключа.
    tracker.call("update", key=key, body="Округлить вниз", labels=["price"])
    tracker.call("set-status", key=key, status="closed")
    again = tracker.call("find-or-create", **given)
    assert (again["issue"]["key"], again["created"], again["reopened"]) == (key, False, True)
    assert tracker.call("get-issue", key=key)["status"] == "open"
    again = tracker.call("find-or-create", **given)
    assert (again["issue"]["key"], again["created"], again["reopened"]) == (key, False, False)
    other = tracker.call("find-or-create", dedupKey="alertname/api", create=ISSUE)
    assert other["created"] and other["issue"]["key"] != key


def test_comment_is_rendered_and_a_lost_one_is_not_repeated(tracker):
    key = tracker.server.add()
    tracker.server.say(key, "Почему?")
    given = {"key": key, "template": "reply.post/answer", "slots": {"answer": "Да", "evidence": "a.py"}}
    made = tracker.interrupted("comment", **given)
    human, kit = comments(tracker, key)
    assert (human["body"], human["author"], human["fromHuman"]) == ("Почему?", PERSON, True)
    assert (kit["body"].split(), kit["author"], kit["fromHuman"], kit["id"]) == (["Да", "a.py"], ME, False, made["id"])
    assert made["url"].startswith("http")
    # Тот же ответ на новый вопрос - новый комментарий.
    tracker.server.say(key, "Точно?")
    assert tracker.call("comment", **given)["id"] != made["id"]


def test_comment_with_a_marker_is_updated(tracker):
    key = tracker.server.add()
    given = {"key": key, "template": "reply.post/answer", "marker": "report"}
    first = tracker.call("comment", **given, slots={"answer": "Да", "evidence": ""})
    # Чужой комментарий с тем же содержимым комплект не правит.
    copied = tracker.server.issue(key)["comments"][0]
    tracker.server.issue(key)["comments"].insert(0, {**copied, "id": 900, "author": PERSON})
    assert tracker.call("comment", **given, slots={"answer": "Нет", "evidence": ""}) == first
    tracker.call("comment", **{**given, "marker": "other"}, slots={"answer": "Нет", "evidence": ""})
    assert [comment["body"].strip() for comment in comments(tracker, key)] == ["Да", "Нет", "Нет"]


def test_status_that_is_already_set_is_not_written_again(tracker):
    key = tracker.server.add()
    for status, shown in (("in-progress", "in-progress"), ("closed", "closed"), ("reopened", "open"), ("in-progress", "in-progress"),
                          ("open", "open"), ("closed", "closed"), ("in-progress", "in-progress")):
        tracker.call("set-status", key=key, status=status)
        assert tracker.call("get-issue", key=key)["status"] == shown
        assert [issue["key"] for issue in tracker.call("find", status=shown)["issues"]] == [key]
        written = len(tracker.server.writes)
        tracker.call("set-status", key=key, status=status)
        assert len(tracker.server.writes) == written


def test_assign_takes_the_token_owner_or_the_named_user(tracker):
    mine, given = tracker.server.add(), tracker.server.add()
    tracker.call("assign", key=mine)
    tracker.call("assign", key=given, user=PERSON)
    assert tracker.call("get-issue", key=mine)["assignees"] == [ME]
    assert tracker.call("get-issue", key=given)["assignees"] == [PERSON]


def test_change_of_another_host_is_linked_once(tracker):
    key = tracker.server.add()
    tracker.call("link-change", key=key, changeUrl="https://git.example.com/acme/shop/pull/3")
    before = tracker.call("get-issue", key=key)
    tracker.call("link-change", key=key, changeUrl="https://git.example.com/acme/shop/pull/3")
    issue = tracker.server.issue(key)
    assert len(issue["comments"]) + len(issue["links"]) == 1
    assert "https://git.example.com/acme/shop/pull/3" in str((issue["comments"], issue["links"]))
    assert tracker.call("get-issue", key=key) == before and before["body"] == "Round it"


def test_data_is_kept_apart_from_what_people_read(tracker):
    key = tracker.server.add()
    assert tracker.call("get-data", key=key)["data"] == {}
    tracker.call("set-data", key=key, data={"count": 1, "text": "<!-- a -->"})
    assert tracker.call("get-data", key=key)["data"] == {"count": 1, "text": "<!-- a -->"}
    tracker.call("set-data", key=key, data={"count": 2})
    assert tracker.call("get-data", key=key)["data"] == {"count": 2}
    issue = tracker.call("get-issue", key=key)
    assert (issue["body"], issue["comments"]) == ("Round it", [])


@pytest.mark.parametrize(("author", "seen"), [(PERSON, True), ("ci[bot]", False), (ME, None)])
def test_author_of_the_last_edit_is_named_when_it_is_known(tracker, author, seen):
    if type(tracker.server) is Jira and author == "ci[bot]":
        seen = True   # Jira Data Center не отличает приложение от человека
    key = tracker.server.add()
    assert "editedByHuman" not in tracker.call("get-issue", key=key)
    tracker.server.edit(key, "other" if seen is not True else "ci[bot]", body="Раньше")
    tracker.server.edit(key, author, title="Цена")
    assert tracker.call("get-issue", key=key).get("editedByHuman") is seen


def test_token_without_the_rights_is_a_finding(tracker):
    assert not tracker.findings("token-scopes")
    tracker.server.denied |= {"write", "ADD_COMMENTS"}
    assert len(tracker.findings("token-scopes")) == 1
    tracker.env = {name: "wrong" for name in tracker.env}
    [line] = tracker.findings("token-scopes")
    assert "401" in line and "wrong" not in line
    tracker.env = {}
    assert len(tracker.findings("token-scopes")) == 1
