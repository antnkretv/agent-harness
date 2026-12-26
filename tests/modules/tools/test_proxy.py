"""ah tools mcp serve: calls of an agent, their record in the journal and the end of the server."""

import json
import os
import signal
import subprocess
import time

import pytest

from .conftest import mcp

CALL = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "find", "arguments": {}}}
LIST = {"jsonrpc": "2.0", "id": 2, "method": "tools/list"}


def test_server_answers_the_role_it_allows(step):
    step.section(shop=mcp(roles=["developer"], env=["SHOP_TOKEN"]))
    [answer] = step.serve("shop", CALL, SHOP_TOKEN="t0ken")
    assert answer == {"jsonrpc": "2.0", "id": 1, "result": "t0ken"}
    assert step.data("tools/mcp.called") == [{"server": "shop", "tool": "find", "role": "developer", "allowed": True}]


def test_other_role_is_refused_with_a_reason(step):
    step.section(shop=mcp(roles=["reviewer"]))
    [answer] = step.serve("shop", CALL)
    [event] = step.data("tools/mcp.called")
    assert (event["role"], event["allowed"]) == ("developer", False)
    assert event["reason"] and event["reason"] in answer["error"]["message"]
    assert step.reached() == []


def test_role_taken_away_is_refused_in_an_open_session(step):
    step.section(shop=mcp(roles=["developer"]))
    with subprocess.Popen(step.machine.command("tools", "mcp", "serve", "shop"), cwd=step.root, env=step.machine.env(), text=True,
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE) as proxy:
        for servers, passes in ({"shop": mcp()}, True), ({"shop": mcp(roles=["reviewer"])}, False), ({}, False):
            step.section(**servers)
            proxy.stdin.write(json.dumps(CALL) + "\n")
            proxy.stdin.flush()
            assert ("result" in json.loads(proxy.stdout.readline())) == passes


# Источник отвечает сколько угодно долго, и ждать его на каждом вызове сессия не должна.
def test_source_that_hangs_does_not_hold_an_open_session(step):
    step.extension_gives(shop=mcp())
    with subprocess.Popen(step.machine.command("tools", "mcp", "serve", "shop"), cwd=step.root, env=step.machine.env(), text=True,
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE) as proxy:
        def answered(message):
            proxy.stdin.write(json.dumps(message) + "\n")
            proxy.stdin.flush()
            return "result" in json.loads(proxy.stdout.readline())
        assert answered(CALL)
        step.module_gives(sleep=40)
        begun = time.monotonic()
        assert answered(CALL) and answered(LIST)
        assert time.monotonic() - begun < 30


# Агент узнает инструменты при старте сессии, до запуска. Данные сервер отдает и мимо инструментов, а пакет несет вызов внутри.
def test_outside_a_run_the_server_only_describes_itself(tools):
    tools.section(shop=mcp())
    read = {"jsonrpc": "2.0", "id": 3, "method": "resources/read", "params": {"uri": "shop://orders"}}
    silent = {"jsonrpc": "2.0", "method": "tools/call", "params": {"name": "find"}}
    answers = tools.serve("shop", CALL, LIST, read, silent, [CALL])
    assert ["error" in answer for answer in answers] == [True, True, False, True]
    assert tools.reached() == ["tools/list"]


def test_server_without_its_secret_does_not_start(tools):
    tools.section(shop=mcp(env=["SHOP_TOKEN"]))
    result = tools.mcp("serve", "shop")
    assert result.code != 0 and "SHOP_TOKEN" in result.err


def gone(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return True
    return False


@pytest.mark.parametrize("end", [lambda proxy: proxy.stdin.close(), lambda proxy: proxy.send_signal(signal.SIGTERM)],
                         ids=["agent left", "agent stopped the proxy"])
def test_server_that_ignores_its_input_ends_with_the_proxy(tools, end):
    tools.section(shop=mcp(run="mkdir -p .fake; echo $$ > .fake/pid; exec sleep 60"))
    proxy = subprocess.Popen(tools.machine.command("tools", "mcp", "serve", "shop"), cwd=tools.root, env=tools.machine.env(),
                             stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        written = tools.root / ".fake" / "pid"
        until = time.monotonic() + 30
        while not (written.exists() and written.read_text()) and time.monotonic() < until:
            time.sleep(0.05)
        end(proxy)
        proxy.wait(30)
        assert gone(int(written.read_text()))
    finally:
        proxy.kill()
        proxy.wait()
        proxy.stdin.close()


# Код сервера значим, только пока агент держит stdin: после ухода агента сервер завершает сам прокси.
@pytest.mark.parametrize(("run", "leaves", "failed"), [
    ("kill -KILL $$", False, True), ("cat > /dev/null; exit 143", True, False)], ids=["server crashed", "agent left"])
def test_only_a_server_that_ends_before_the_agent_is_a_failure(tools, run, leaves, failed):
    tools.section(shop=mcp(run=run))
    with subprocess.Popen(tools.machine.command("tools", "mcp", "serve", "shop"), cwd=tools.root, env=tools.machine.env(),
                          stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) as proxy:
        if leaves:
            proxy.stdin.close()
        assert (proxy.wait(30) != 0) == failed
