"""Comments, reviews and threads of the git contract, the same on every hosting."""

import pytest

from tests.modules.git.extensions.products import COMMENT, HEAD, MAIN, OTHER

ANSWER = {"number": 12, "template": "reply.post/answer", "slots": {"answer": "Yes", "evidence": ["a", "b"]}}
FINDING = {"ruleId": "review/code", "level": "warning", "message": {"text": "Notes are lost\n\nSave them"},
           "locations": [{"physicalLocation": {"artifactLocation": {"uri": "notes.txt"}, "region": {"startLine": 3}}}]}
OUTSIDE = {**FINDING, "message": {"text": "Out of the diff"}, "locations": [
    {"physicalLocation": {"artifactLocation": {"uri": "notes.txt"}, "region": {"startLine": 90}}}]}
WHOLE = {"ruleId": "review/requirements", "message": {"text": "No export"}}
REVIEW = {"number": 12, "headSha": HEAD, "verdict": "changes", "body": "Two problems", "findings": [FINDING]}
OWN_PAIR = "<!-- toc -->\nList\n<!-- /toc -->"
NONE = {"id": "", "verdict": "", "body": "", "findings": []}


@pytest.fixture
def change(hosting):
    hosting.server.add(draft=False)
    return hosting


def test_comment_is_signed_and_a_lost_answer_does_not_double_it(change):
    done = change.repeated("comment", **ANSWER)
    [comment] = change.server.comments
    assert comment["body"] == "Yes\n\n- a\n- b\n\n<!-- agent -->"
    assert done["id"] == str(comment["id"]) and done["url"].endswith(done["id"])
    change.server.said("dev", "And this?")
    assert change.done("comment", **ANSWER)["id"] != done["id"]


def test_comment_with_a_marker_is_rewritten_and_one_of_another_person_is_not(change):
    first = change.done("comment", **ANSWER, marker="run-1")
    quoted = change.server.said("dev", change.server.comments[0]["body"])
    other = change.done("comment", **ANSWER, marker="run-12")
    again = change.done("comment", **{**ANSWER, "slots": {"answer": "No", "evidence": []}}, marker="run-1")
    assert again["id"] == first["id"] != other["id"]
    assert [comment["body"].startswith("No") for comment in change.server.comments] == [True, False, False]
    assert quoted["body"].startswith("Yes")


def test_text_in_the_description_has_its_own_place(change):
    before = change.server.changes[12]["body"]
    block = {**ANSWER, "place": "description"}
    change.repeated("comment", **block, marker="cost")
    change.done("comment", **{**block, "slots": {"answer": "Later", "evidence": []}}, marker="round")
    described = change.server.changes[12]
    described["body"] = described["body"].replace("\n", "\r\n")   # так сохраняет описание сайт
    change.done("comment", **{**block, "slots": {"answer": "Never", "evidence": []}}, marker="cost")
    body = change.server.changes[12]["body"]
    assert body.startswith(before) and [body.count(word) for word in ("Yes", "Never", "Later")] == [0, 1, 1]
    assert change.server.comments == []


def test_update_of_the_change_keeps_texts_in_its_description(change):
    block = {**ANSWER, "place": "description", "marker": "cost"}
    change.done("comment", **block)
    change.done("open-change", number=12, branch="feature/7-notes", base="main", title="feat: 7 Notes", slots={"Body": OWN_PAIR},
                draft=False)
    change.done("open-change", number=12, branch="feature/7-notes", base="main", title="feat: 7 Notes", slots={"Body": OWN_PAIR},
                draft=False)
    body = change.server.changes[12]["body"]
    assert body.startswith(OWN_PAIR) and (body.count("Yes"), body.count("List")) == (1, 1)
    change.done("comment", **{**block, "slots": {"answer": "Never", "evidence": []}})
    assert "Yes" not in change.server.changes[12]["body"]


def test_text_in_the_description_needs_a_marker(change):
    assert change.status("comment", **ANSWER, place="description") == "error"
    assert not change.server.writes


# По id треда ответ исполнителя находит свое замечание.
def test_review_comes_back_as_it_was_given_with_threads_of_findings(change):
    assert change.done("get-review", number=12, headSha=HEAD) == NONE
    id_ = change.repeated("submit-review", **REVIEW)["id"]
    [thread] = change.server.threads
    assert change.done("get-review", number=12, headSha=HEAD) == {
        "id": id_, "verdict": "changes", "body": "Two problems", "findings": [{**FINDING, "thread": thread["id"]}]}
    assert change.done("get-review", number=12, headSha=OTHER) == NONE
    assert change.done("get-review", number=12, headSha=HEAD, after=id_) == NONE


def test_text_of_a_review_without_findings_is_its_finding(change):
    change.done("submit-review", **{**REVIEW, "findings": []})
    [found] = change.done("get-review", number=12, headSha=HEAD)["findings"]
    assert found["message"]["text"] == REVIEW["body"]


def test_next_round_on_the_same_head_has_its_own_review(change):
    first = change.done("submit-review", **REVIEW)["id"]
    assert change.done("submit-review", **REVIEW)["id"] == first
    second = change.done("submit-review", **{**REVIEW, "verdict": "approve", "findings": []}, after=first)["id"]
    found = change.done("get-review", number=12, headSha=HEAD)
    assert second != first and (found["id"], found["verdict"], found["findings"]) == (second, "approve", [])


# Треда у такого замечания нет, но исполнитель отвечает и на него.
def test_finding_without_a_line_of_the_diff_comes_back_from_the_text(change):
    arrow = {**WHOLE, "message": {"text": "No export --> no <!-- ah-review --> mark\n\n/close it"}}
    change.done("submit-review", **{**REVIEW, "findings": [FINDING, OUTSIDE, arrow]})
    found = change.done("get-review", number=12, headSha=HEAD)
    [thread] = change.server.threads
    assert found["findings"] == [{**FINDING, "thread": thread["id"]}, OUTSIDE, arrow]
    assert "notes.txt:90" in found["body"] and "Out of the diff" in found["body"] and "No export" in found["body"]


def test_label_separates_reviews_of_rounds(change):
    old = change.done("submit-review", **REVIEW)["id"]
    request = {"number": 12, "headSha": HEAD, "beforeLabel": "run-review"}
    assert change.done("get-review", **request)["id"] == old
    change.done("label", number=12, add=["run-review"], remove=[])
    change.done("submit-review", **REVIEW, after=old)
    assert change.done("get-review", **request)["id"] == old


# Вердикт решает, пойдет ли PR дальше, а отзыв на публичный PR пишет любой.
def test_review_of_an_outsider_or_without_the_kit_is_not_a_verdict(change):
    change.done("submit-review", **{**REVIEW, "verdict": "approve", "findings": []})
    change.server.members.discard("ah-ci")
    assert change.done("get-review", number=12, headSha=HEAD) == NONE


def test_reviews_are_read_with_the_change(change):
    id_ = change.done("submit-review", **REVIEW)["id"]
    found = change.done("get-change", number=12)
    assert [(review["id"], review["author"]) for review in found["reviews"]] == [(id_, "ah-ci")]
    assert found["comments"] == []
    assert [(thread["path"], thread["line"]) for thread in found["threads"]] == [("notes.txt", 3)]


def test_answers_go_to_their_threads_once(change):
    one, two = change.server.thread("Lost"), change.server.thread("Slow", "Fixed", author="dev")
    answers = [{"thread": one["id"], "body": "Fixed"}, {"thread": two["id"], "body": "Fixed"}]
    done = change.repeated("reply-thread", number=12, answers=answers)
    assert [len(thread["comments"]) for thread in (one, two)] == [2, 3]
    assert done["id"] == str(two["comments"][-1]["id"])
    assert not change.written("reply-thread", number=12, answers=answers)


def test_thread_is_resolved(change):
    thread, other = change.server.thread("Lost"), change.server.thread("Slow")
    change.done("resolve-thread", number=12, thread=thread["id"])
    assert (thread["resolved"], other["resolved"]) == (True, False)
    assert change.status("resolve-thread", number=12, thread="unknown") == "error"


def test_talk_goes_with_the_token_of_comments_and_the_rest_with_the_main_one(change):
    for action, given, token in (("comment", ANSWER, COMMENT), ("submit-review", REVIEW, COMMENT),
                                 ("set-base", {"number": 12, "base": "develop"}, MAIN)):
        change.server.tokens.clear()
        change.done(action, **given)
        assert set(change.server.tokens) == {token}


def test_job_of_a_review_works_with_the_token_of_comments_alone(change):
    change.tokens = {"AH_GIT_COMMENT_TOKEN": COMMENT}
    change.done("get-change", number=12)
    assert set(change.server.tokens) == {COMMENT}


# Без токена комментариев отзыв идет с токеном задания, которому писать нельзя.
def test_refused_review_names_the_secret_it_lacks(change):
    [main] = [name for name in change.tokens if name != "AH_GIT_COMMENT_TOKEN"]
    change.tokens = {main: "job-token"}
    result = change.call("submit-review", **REVIEW)
    assert result.code == 3 and "AH_GIT_COMMENT_TOKEN" in result.err + result.out
