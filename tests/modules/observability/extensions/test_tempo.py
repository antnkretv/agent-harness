"""observability.tempo: queries of the Tempo HTTP API."""

import pytest

START, END = "1798279200", "1798282800"


def search(path, asked):
    """Up to limit found traces, as /api/search returns them."""
    return {"traces": [{"traceID": f"{number:x}", "rootServiceName": "shop", "rootTraceName": "GET /", "durationMs": 9,
                        "startTimeUnixNano": f"{END}000000000"} for number in range(int(asked["limit"][0]))][:3],
            "metrics": {"totalBlocks": 1}}


def span(name, start):
    return {"traceId": "L/4=", "spanId": name, "name": name, "startTimeUnixNano": str(start), "endTimeUnixNano": "2000"}


def trace(path, asked):
    """Answer of /api/v2/traces/<id>: spans go by service, not by time."""
    blocks = {"db": [span("select", 1300), span("connect", 1200)], "shop": [span("checkout", 999), span("cart", 1100)]}
    return {"trace": {"resourceSpans": [
        {"resource": {"attributes": [{"key": "service.name", "value": {"stringValue": service}}]},
         "scopeSpans": [{"scope": {"name": "http"}, "spans": spans}]} for service, spans in blocks.items()]}, "metrics": {}}


def names(answer):
    return {span["name"] for block in answer["result"]["trace"]["resourceSpans"]
            for scope in block["scopeSpans"] for span in scope["spans"]}


def test_search_covers_the_window(connect):
    source = connect("tempo", search, prefix="/api/datasources/proxy/uid/tempo")
    source.query(op="query", signal="traces", expr="{ status = error }", end="2026-12-26T14:00:00+03:00")
    path, asked = source.request()
    assert path == "/api/datasources/proxy/uid/tempo/api/search"
    assert (asked["q"], asked["start"], asked["end"]) == (["{ status = error }"], [START], [END])


@pytest.mark.parametrize(("limit", "kept", "truncated"), [(2, 2, True), (3, 3, False)])
def test_traces_over_the_limit_are_cut(connect, limit, kept, truncated):
    answer = connect("tempo", search).query(op="query", signal="traces", expr="{}", limit=limit)
    assert (len(answer["result"]["traces"]), answer["truncated"]) == (kept, truncated)


def test_nothing_found_is_an_answer(connect):
    source = connect("tempo", lambda path, asked: {"metrics": {"totalBlocks": 1}})
    assert source.query(op="query", signal="traces", expr="{}")["truncated"] is False


def test_long_trace_keeps_its_first_spans(connect):
    source = connect("tempo", trace)
    answer = source.query(op="trace", signal="traces", traceId="2f3e", limit=2)
    assert (names(answer), answer["truncated"]) == ({"checkout", "cart"}, True)
    assert len(answer["result"]["trace"]["resourceSpans"]) == 1
    path, _ = source.request()
    assert path == "/api/v2/traces/2f3e"


def test_whole_trace_is_not_truncated(connect):
    source = connect("tempo", trace)
    assert source.query(op="trace", signal="traces", traceId="2f3e") == {"result": trace("", {}), "truncated": False}


def test_trace_id_does_not_change_the_address(connect):
    source = connect("tempo", trace)
    source.query(op="trace", signal="traces", traceId="../search?q=1")
    assert source.received[0][1].startswith("/api/v2/traces/..%2Fsearch%3Fq%3D1")


def test_labels_of_the_window(connect):
    source = connect("tempo", lambda path, asked: {"tagNames": ["http.method", "name", "service.name"], "metrics": {}})
    assert source.query(op="labels", signal="traces", limit=2) == {
        "result": {"tagNames": ["http.method", "name"], "metrics": {}}, "truncated": True}
    path, asked = source.request()
    assert path == "/api/search/tags" and (asked["start"], asked["end"]) == ([START], [END])
