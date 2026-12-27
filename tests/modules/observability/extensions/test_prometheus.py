"""observability.prometheus: queries of the Prometheus HTTP API."""

import pytest


def matrix(count):
    """Answer of /api/v1/query_range."""
    return {"status": "success", "data": {"resultType": "matrix", "result": [
        {"metric": {"__name__": "up", "instance": str(number)}, "values": [[1798279200, "1"]]} for number in range(count)]}}


def test_expression_is_evaluated_over_the_window(connect):
    source = connect("prometheus", lambda path, asked: matrix(1), prefix="/api/datasources/proxy/uid/prom")
    assert source.query(op="query", signal="metrics", expr='up{job="a b"}') == {"result": matrix(1), "truncated": False}
    path, asked = source.request()
    assert path == "/api/datasources/proxy/uid/prom/api/v1/query_range"
    assert (asked["query"], asked["start"], asked["end"]) == (['up{job="a b"}'], ["2026-12-26T10:00:00Z"], ["2026-12-26T11:00:00Z"])


# Prometheus отказывает в запросе с шагом меньше окна / 11000, а ряд без прореживания не помещается в контекст агента.
def test_step_grows_with_the_window(connect):
    source = connect("prometheus", lambda path, asked: matrix(1))
    source.query(op="query", signal="metrics", expr="up", start="2026-11-26T11:00:00Z")
    _, asked = source.request()
    assert 30 * 86400 / float(asked["step"][0]) <= 100


@pytest.mark.parametrize(("limit", "kept", "truncated"), [({"limit": 2}, 2, True), ({"limit": 500}, 500, False), ({}, None, True)])
def test_series_over_the_limit_are_cut(connect, limit, kept, truncated):
    source = connect("prometheus", lambda path, asked: matrix(500))
    answer = source.query(op="query", signal="metrics", expr="up", **limit)
    found = len(answer["result"]["data"]["result"])
    assert (found == kept if kept else 0 < found < 500) and answer["truncated"] is truncated


def test_scalar_has_no_rows_to_cut(connect):
    scalar = {"status": "success", "data": {"resultType": "scalar", "result": [1798279200, "1"]}}
    source = connect("prometheus", lambda path, asked: scalar)
    assert source.query(op="query", signal="metrics", expr="1", limit=1) == {"result": scalar, "truncated": False}


def test_labels_of_the_window(connect):
    source = connect("prometheus", lambda path, asked: {"status": "success", "data": ["__name__", "instance", "job"]})
    assert source.query(op="labels", signal="metrics", limit=2) == {
        "result": {"status": "success", "data": ["__name__", "instance"]}, "truncated": True}
    path, asked = source.request()
    assert path == "/api/v1/labels" and {"start", "end"} <= asked.keys()
