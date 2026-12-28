"""tools.lsp: server lsp for agents and the bridge that serves the declared language servers through it."""

import hashlib
import json
import os
import subprocess
import sys
import tarfile

import pytest

from tests.conftest import VERSION

from ..conftest import LSP, mcp

CALL = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "lsp_goto_definition", "arguments": {}}}

# Отвечает своим конфигом и тем, что напечатал каждый языковой сервер, и живет, пока его не завершат, как настоящий мост.
BRIDGE = f"""\
#!{sys.executable}
import json, os, subprocess, sys, time

for line in sys.stdin:
    config = json.load(open(".lsp-mcp.json", encoding="utf-8"))
    said = {{server["id"]: subprocess.run([server["command"], *server["args"]], capture_output=True, text=True).stdout.strip()
            for server in config["servers"]}}
    print(json.dumps({{"jsonrpc": "2.0", "id": json.loads(line)["id"], "result": {{
        "config": config, "said": said, "root": os.environ["LSP_WORKSPACE_ROOT"], "pid": os.getpid(), "dir": os.getcwd()}}}}), flush=True)
time.sleep(60)
"""


def program(tools, name, text="echo $0 $*"):
    file = tools.machine.home / "bin" / name
    file.write_text(f"#!/bin/sh\n{text}\n", encoding="utf-8")
    file.chmod(0o755)


@pytest.fixture
def declared(step):
    """Project on a step of the developer with tools.lsp and tools.fake enabled."""
    config = json.loads((step.root / ".ah/config.yaml").read_text(encoding="utf-8"))
    step.write(".ah/config.yaml", json.dumps({**config, "tools": ["lsp", *config["tools"]]}))
    return step


@pytest.fixture
def lsp(declared, tmp_path):
    """The same project after ah install of a release whose lsp-mcp-server is a fake."""
    (tmp_path / "lsp-mcp-server").write_text(BRIDGE, encoding="utf-8")
    (tmp_path / "lsp-mcp-server").chmod(0o755)
    release = declared.machine.cache / "kit" / VERSION
    file = release / "modules" / "tools" / "extensions" / "lsp" / "extension.json"
    manifest = json.loads(file.read_text(encoding="utf-8"))
    manifest["tools"]["lsp-mcp-server"]["install"] = f"cp '{tmp_path}/lsp-mcp-server' ."
    file.write_text(json.dumps(manifest), encoding="utf-8")
    archive = tmp_path / "mirror" / "download" / f"v{VERSION}" / f"agent-harness-{VERSION}.tar.gz"
    archive.parent.mkdir(parents=True)
    with tarfile.open(archive, "w:gz") as tar:
        tar.add(release, release.name)
    declared.lock(sha256=hashlib.sha256(archive.read_bytes()).hexdigest())
    declared.machine.write_config({"mirror": (tmp_path / "mirror").as_uri()})
    result = declared.ah("install")
    assert result.code == 0, result.err
    return declared


def answer(tools):
    [found] = tools.serve("lsp", CALL)
    return found["result"]


def test_agent_gets_the_bridge_as_one_server(tools):
    tools.section(python=LSP)
    assert "lsp: {use: lsp}" in tools.mcp("add", "lsp").err
    tools.section(python=LSP, lsp={"use": "lsp"})
    assert tools.files("add", "lsp")
    listed = {entry["name"]: entry for entry in json.loads(tools.mcp("list").out)["servers"]}
    assert listed.keys() == {"python", "lsp"}
    assert (listed["lsp"]["kind"], listed["lsp"]["source"]) == ("mcp", "tools.lsp")
    assert listed["lsp"]["agents"] == ["fake", "other"]


def test_bridge_serves_language_servers_of_the_config_and_of_modules(lsp):
    program(lsp, "pyls")
    program(lsp, "gols")
    lsp.section(python={**LSP, "run": "pyls --stdio 'a b'", "paths": ["**/*.py", "src/**/*.{pyi,pyx}"]}, shop=mcp())
    lsp.module_gives(go={"kind": "lsp", "run": "gols", "paths": ["**/*.go"]}, broken={"kind": "lsp"})
    found = answer(lsp)
    assert {server["id"]: server["extensions"] for server in found["config"]["servers"]} == {
        "python": [".py", ".pyi", ".pyx"], "go": [".go"]}
    assert found["said"]["python"].endswith("pyls --stdio a b")
    assert found["root"] == str(lsp.root)


# Запуск отсутствующей программы мост ждет до срока запроса, а роль и переменную языкового сервера никто не сверит.
@pytest.mark.parametrize(("fields", "reason"), [
    ({"run": "absent-ls"}, "absent-ls"), ({"roles": ["reviewer"]}, "roles"), ({"env": ["LS_TOKEN"]}, "LS_TOKEN"),
    ({"paths": ["**/Dockerfile"]}, "paths")], ids=["not installed", "roles", "no variable", "no file extension"])
def test_language_server_that_cannot_be_served_is_named_and_left_out(lsp, fields, reason):
    program(lsp, "pyls")
    lsp.section(python=LSP, other={"kind": "lsp", "run": "pyls", "paths": ["**/*.x"], **fields})
    result = lsp.mcp("serve", "lsp", input=json.dumps(CALL) + "\n")
    assert [server["id"] for server in json.loads(result.out)["result"]["config"]["servers"]] == ["python"]
    assert "other" in result.err and reason in result.err


# В репозитории несколько приложений: сервер от корня репозитория находит ссылки только в первом решении.
def test_dotnet_and_typescript_servers_start_in_the_directory_of_the_app(lsp):
    program(lsp, "csharp-ls")
    program(lsp, "typescript-language-server")
    lsp.section(**{"csharp-ls": {"kind": "lsp", "run": "csharp-ls", "paths": ["**/*.cs"]},
                   "typescript-language-server": {"kind": "lsp", "run": "typescript-language-server --stdio", "paths": ["**/*.ts"]}})
    roots = {server["id"]: server["rootPatterns"] for server in answer(lsp)["config"]["servers"]}
    assert "*.sln" in roots["csharp-ls"] and "package.json" in roots["typescript-language-server"]


# csharp-ls не ищет .NET по PATH.
def test_language_server_gets_the_directory_of_dotnet(lsp, monkeypatch):
    monkeypatch.delenv("DOTNET_ROOT", raising=False)
    program(lsp, "dotnet")
    program(lsp, "csharp-ls", "echo $DOTNET_ROOT")
    lsp.section(cs={"kind": "lsp", "run": "csharp-ls", "paths": ["**/*.cs"]})
    assert answer(lsp)["said"]["cs"] == str(lsp.machine.home / "bin")


def test_doctor_names_programs_of_language_servers_that_are_not_installed(declared):
    program(declared, "pyls")
    declared.section(python=LSP, go={"kind": "lsp", "run": "gols --stdio", "paths": ["**/*.go"]})
    found = [line for line in declared.ah("doctor").lines() if "tools.lsp/programs" in line]
    assert [name in line for line, name in zip(found, ("lsp-mcp-server", "gols"), strict=True)] == [True, True]


def test_bridge_that_is_not_installed_is_named(declared):
    with subprocess.Popen(declared.machine.command("tools", "mcp", "serve", "lsp"), cwd=declared.root, env=declared.machine.env(),
                          text=True, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as proxy:
        assert proxy.wait(30) != 0
        assert "lsp-mcp-server" in proxy.stderr.read()


def test_bridge_ends_with_the_agent_and_leaves_no_files(lsp):
    with subprocess.Popen(lsp.machine.command("tools", "mcp", "serve", "lsp"), cwd=lsp.root, env=lsp.machine.env(), text=True,
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE) as proxy:
        proxy.stdin.write(json.dumps(CALL) + "\n")
        proxy.stdin.flush()
        found = json.loads(proxy.stdout.readline())["result"]
        assert os.path.isdir(found["dir"])
        proxy.stdin.close()
        assert proxy.wait(30) == 0
    assert not os.path.exists(found["dir"])
    with pytest.raises(ProcessLookupError):
        os.kill(found["pid"], 0)
