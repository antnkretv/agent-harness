"""observability.loki: queries of the Loki HTTP API."""

import pytest

# Время по убыванию, так Loki отдает строки при direction=backward.
LINES = {"api": [("9", "timeout"), ("6", "retry"), ("1", "start")], "db": [("8", "lock"), ("2", "start")]}


def logs(path, asked):
    """Newest lines up to the limit, grouped by stream, as /loki/api/v1/query_range returns them."""
    assert asked["direction"] == ["backward"]
    newest = sorted(((at, app, line) for app, lines in LINES.items() for at, line in lines), reverse=True)
    kept = newest[:int(asked["limit"][0])]
    streams = {app: [[at, line] for at, name, line in kept if name == app] for app in LINES}
    return {"status": "success", "data": {"resultType": "streams", "result": [
        {"stream": {"app": app}, "values": values} for app, values in streams.items() if values], "stats": {}}}


def rows(answer):
    return sorted((line for stream in answer["result"]["data"]["result"] for _, line in stream["values"]))


def test_log_query_covers_the_window(connect):
    source = connect("loki", logs, prefix="/api/datasources/proxy/uid/loki")
    source.query(op="query", signal="logs", expr='{app="api"} |= "timeout"')
    path, asked = source.request()
    assert path == "/api/datasources/proxy/uid/loki/loki/api/v1/query_range"
    assert (asked["query"], asked["start"], asked["end"]) == (['{app="api"} |= "timeout"'], ["2026-12-26T10:00:00Z"],
                                                              ["2026-12-26T11:00:00Z"])


@pytest.mark.parametrize(("limit", "kept", "truncated"), [
    (1, ["timeout"], True), (2, ["lock", "timeout"], True), (5, ["lock", "retry", "start", "start", "timeout"], False)])
def test_newest_lines_stay_within_the_limit(connect, limit, kept, truncated):
    answer = connect("loki", logs).query(op="query", signal="logs", expr='{app=~".+"}', limit=limit)
    assert (rows(answer), answer["truncated"]) == (kept, truncated)
    assert all(stream["values"] for stream in answer["result"]["data"]["result"])


def test_series_of_a_metric_query_are_cut_too(connect):
    series = [{"metric": {"app": str(number)}, "values": [[1798279200, "1"]]} for number in range(500)]
    source = connect("loki", lambda path, asked: {"status": "success", "data": {"resultType": "matrix", "result": series}})
    answer = source.query(op="query", signal="logs", expr="sum by (app) (rate({app=~\".+\"}[5m]))")
    assert 0 < len(answer["result"]["data"]["result"]) < 500 and answer["truncated"]


# Свой шаг Loki дает до 250 точек на ряд, такой ответ не помещается в контекст агента.
def test_step_grows_with_the_window(connect):
    source = connect("loki", logs)
    source.query(op="query", signal="logs", expr="{}", start="2026-11-26T11:00:00Z")
    _, asked = source.request()
    assert 30 * 86400 / float(asked["step"][0]) <= 100


def test_labels_of_the_window(connect):
    source = connect("loki", lambda path, asked: {"status": "success", "data": ["app", "level", "pod"]})
    assert source.query(op="labels", signal="logs", limit=2) == {
        "result": {"status": "success", "data": ["app", "level"]}, "truncated": True}
    path, asked = source.request()
    assert path == "/loki/api/v1/labels" and {"start", "end"} <= asked.keys()


# Loki не пишет поле data, если меток нет.
def test_window_without_labels_is_an_answer(connect):
    source = connect("loki", lambda path, asked: {"status": "success"})
    assert source.query(op="labels", signal="logs") == {"result": {"status": "success"}, "truncated": False}
