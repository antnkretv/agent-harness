"""What every built-in source of the observability module does the same way."""

import json
import subprocess

import pytest

from tests.modules.observability.extensions.conftest import WINDOW

SIGNALS = {"prometheus": "metrics", "loki": "logs", "tempo": "traces"}
QUERIES = {"alertmanager": {}, **{name: {"op": "query", "signal": signal, "expr": "up", **WINDOW}
                                  for name, signal in SIGNALS.items()}}


@pytest.mark.parametrize("name", QUERIES)
def test_refusal_of_the_product_is_the_cause(connect, name):
    result = connect(name, lambda path, asked: (400, "parse error at line 1, col 3")).ask(QUERIES[name])
    assert result.refused(3) and "400" in result.err and "parse error at line 1, col 3" in result.err


@pytest.mark.parametrize("name", ["prometheus", "loki"])
def test_operation_the_source_lacks_is_named(connect, name):
    source = connect(name, lambda path, asked: {})
    result = source.ask({"op": "trace", "signal": SIGNALS[name], "traceId": "2f3e", **WINDOW})
    assert result.refused(3) and "trace" in result.err and "KeyError" not in result.err
    assert not source.received


def test_token_is_optional(connect):
    source = connect("alertmanager", lambda path, asked: [])
    source.token = {}
    source.data({})
    assert "Authorization" not in source.received[0][2]


def test_server_of_the_module_reads_all_the_sources(project, product):
    empty = {"status": "success", "data": {"resultType": "streams", "result": []}}
    answers = {"alertmanager": [], "prometheus": empty, "loki": empty, "tempo": {"traces": []}}
    started = {name: product(lambda *request, found=found: (200, {}, json.dumps(found).encode()))
               for name, found in answers.items()}
    project.config({"observability": [{"use": name, "url": url} for name, (url, _) in started.items()]})
    calls = [{"name": "alerts" if name == "alertmanager" else "query", "arguments": arguments} for name, arguments in QUERIES.items()]
    result = project.ah("observability", "serve", input="".join(
        json.dumps({"jsonrpc": "2.0", "id": number, "method": "tools/call", "params": params}) + "\n"
        for number, params in enumerate(calls)))
    replies = [json.loads(line)["result"] for line in result.out.splitlines()]
    assert [reply["isError"] for reply in replies] == [False] * len(calls), result.out
    assert [len(received) for _, received in started.values()] == [1] * len(calls)
