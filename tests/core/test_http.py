"""core.api.http: requests to the API of a product."""

import json

import pytest

from core.api import http
from core.api.types import ApiError


@pytest.fixture(autouse=True)
def quick(monkeypatch):
    """Repeats go without a pause."""
    monkeypatch.setattr("time.sleep", lambda seconds: None)


def turns(*answers):
    """Answers in turn."""
    left = iter(answers)
    return lambda *request: next(left)


def test_body_goes_as_json_and_a_refusal_is_an_answer(product):
    url, requests = product(turns((422, {"X-Reason": "title"}, b'{"message": "no title"}')))
    answer = http.request("POST", f"{url}/issues", headers={"X-Token": "t"}, body={"title": "Скидка"})
    assert (answer["status"], answer["headers"]["x-reason"], json.loads(answer["body"])) == (422, "title", {"message": "no title"})
    method, path, headers, body = requests[0]
    assert (method, path, headers["X-Token"], json.loads(body)) == ("POST", "/issues", "t", {"title": "Скидка"})
    assert headers["Content-Type"] == "application/json"


def test_headers_stay_with_their_server(product):
    other, received = product(turns((200, {}, b"log")))
    url, requests = product(turns((302, {"Location": "/moved"}, b""), (302, {"Location": f"{other}/log"}, b"")))
    assert http.request("GET", f"{url}/log", headers={"PRIVATE-TOKEN": "t"})["body"] == b"log"
    assert ["Private-token" in {name.capitalize() for name in headers} for _, _, headers, _ in [*requests, *received]] \
        == [True, True, False]


def test_only_a_read_is_repeated(product):
    url, requests = product(turns((503, {}, b""), (200, {}, b"ok"), (503, {}, b"")))
    assert http.request("GET", url)["body"] == b"ok"
    assert http.request("POST", url, body={})["status"] == 503
    assert [method for method, *_ in requests] == ["GET", "GET", "POST"]


@pytest.mark.parametrize("address", ["http://127.0.0.1:1/api", "http://user:secret@127.0.0.1:1/api"])
def test_no_answer_is_an_error_without_the_login(address):
    with pytest.raises(ApiError) as error:
        http.request("GET", address)
    assert "127.0.0.1:1" in str(error.value) and "secret" not in str(error.value)
