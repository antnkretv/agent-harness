"""Common action servers of the stack module: language servers of the enabled stacks."""

import json

import pytest

from tests.conftest import write_extension

CALLER = "agents.fake"


def servers(project, *stacks):
    """Data of stack.servers in a project whose apps use these fake stacks, given as id and capabilities."""
    apps = []
    for number, (name, capabilities) in enumerate(stacks):
        write_extension(project.fake(name), {"id": name, "implements": "stack", "run": "ext.py", "actions": [],
                                             "capabilities": capabilities})
        apps.append({"dir": f"app{number}", "path": str(project.fake(name))})
    project.manifest(CALLER, requires=["stack.servers"])
    project.config({"stack": apps})
    result = project.ah("call", "stack.servers", input="{}", env={"AH_EXTENSION": CALLER})
    assert result.code == 0, result.err or result.out
    return json.loads(result.out)["data"]


def test_servers_of_every_stack_come_as_declared(project):
    one, two = {"kind": "lsp", "run": "one --stdio", "paths": ["**/*.one"]}, {"own": {"field": 1}}
    assert servers(project, ("stack.one", {"servers": {"one-ls": one}}), ("stack.two", {"servers": {"two-ls": two}}),
                   ("stack.one", {"servers": {"one-ls": one}})) == {"one-ls": one, "two-ls": two}


def test_stack_without_language_server_gives_none(project):
    assert servers(project, ("stack.plain", {})) == {}


@pytest.mark.parametrize(("stack", "server"), [("dotnet", "csharp-ls"), ("node", "typescript-language-server")])
def test_language_server_is_installed_only_for_the_bridge(project, stack, server):
    program = project.machine.home / "bin" / server
    project.machine.env()
    program.write_text("#!/bin/sh\n", encoding="utf-8")
    program.chmod(0o755)
    config = {"stack": [{"use": stack, "dir": "."}], "checks": {"project/server": {"run": server, "format": "exit-code"}}}
    for tools, found in ({}, False), ({"tools": "lsp"}, True):
        project.config({**config, **tools})
        assert ("core/gate-tools" in project.ah("doctor").findings()) == found
