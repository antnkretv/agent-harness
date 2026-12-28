"""ah tools mcp add, remove and list, common action role-servers and doctor check of registered servers."""

import json
import subprocess
import tomllib

from .conftest import JSON_FILE, LSP, TOML_FILE, mcp

OWN = {"command": "ah", "args": ["tools", "mcp", "serve", "shop"]}
THEIRS = {"command": "npx", "args": ["shop"]}
TOML = '# mine\nmodel = "x"\n\n[mcp_servers.docs]\ncommand = "docs"\n\n[tui]\ntheme = "dark"\n'


def in_json(tools):
    return json.loads(tools.home(JSON_FILE).read_text(encoding="utf-8"))


def in_toml(tools):
    return tomllib.loads(tools.home(TOML_FILE).read_text(encoding="utf-8"))


def findings(tools):
    return [line for line in tools.ah("doctor").lines() if "tools/servers-registered" in line]


def test_add_and_remove_touch_only_the_record_of_the_server(tools):
    tools.section(shop=mcp())
    before = {"theme": "dark", "mcpServers": {"docs": THEIRS}}
    tools.agent_file(JSON_FILE, json.dumps(before))
    tools.agent_file(TOML_FILE, TOML)
    assert len(tools.files("add", "shop")) == 2
    assert in_json(tools) == {**before, "mcpServers": {"docs": THEIRS, "shop": OWN}}
    assert in_toml(tools) == {**tomllib.loads(TOML), "mcp_servers": {"docs": {"command": "docs"}, "shop": OWN}}
    assert len(tools.files("remove", "shop")) == 2
    assert in_json(tools) == before
    assert tools.home(TOML_FILE).read_text(encoding="utf-8").strip() == TOML.strip()


# Файл первого агента уже записан, второго - нет: так выглядит обрыв между ними.
def test_add_and_remove_finish_what_was_interrupted(tools):
    tools.section(shop=mcp())
    tools.files("add", "shop")
    tools.home(TOML_FILE).unlink()
    tools.files("add", "shop")
    assert in_json(tools)["mcpServers"] == in_toml(tools)["mcp_servers"] == {"shop": OWN}
    tools.home(JSON_FILE).unlink()
    tools.files("remove", "shop")
    assert not in_toml(tools).get("mcp_servers")


def test_remove_keeps_a_comment_after_the_record(tools):
    rest = "  # mine\n[tui]\ntheme = \"dark\"\n"
    tools.section(shop=mcp())
    tools.files("add", "shop")
    file = tools.home(TOML_FILE)
    tools.agent_file(TOML_FILE, file.read_text(encoding="utf-8") + rest)
    tools.files("remove", "shop")
    assert file.read_text(encoding="utf-8") == rest


# Агент подключает несколько серверов сразу, и каждая команда правит один и тот же файл.
def test_servers_added_at_once_all_stay(tools):
    names = [f"shop{number}" for number in range(6)]
    tools.section(**{name: mcp() for name in names})
    started = [subprocess.Popen(tools.machine.command("tools", "mcp", "add", name), cwd=tools.root, env=tools.machine.env(),
                                stdout=subprocess.DEVNULL) for name in names]
    assert [process.wait(60) for process in started] == [0] * len(names)
    assert set(in_json(tools)["mcpServers"]) == set(in_toml(tools)["mcp_servers"]) == set(names)


def test_add_changes_no_file_when_one_cannot_be_changed(tools):
    tools.section(shop=mcp())
    text = 'mcp_servers = {docs = {command = "docs"}}\n'
    tools.agent_file(TOML_FILE, text)
    assert tools.mcp("add", "shop").code != 0
    assert not tools.home(JSON_FILE).exists()
    assert tools.home(TOML_FILE).read_text(encoding="utf-8") == text


def test_remove_changes_no_file_when_one_cannot_be_changed(tools):
    tools.section(shop=mcp())
    tools.files("add", "shop")
    tools.agent_file(TOML_FILE, 'mcp_servers = {shop = {command = "ah", args = ["tools", "mcp", "serve", "shop"]}}\n')
    assert tools.mcp("remove", "shop").code != 0
    assert in_json(tools)["mcpServers"] == in_toml(tools)["mcp_servers"] == {"shop": OWN}


def test_record_the_user_made_stays(tools):
    tools.section(shop=mcp())
    tools.agent_file(TOML_FILE, '[mcp_servers.shop]\ncommand = "npx"\nargs = ["shop"]\n')
    assert tools.mcp("add", "shop").code != 0
    assert not tools.home(JSON_FILE).exists()
    assert tools.files("remove", "shop") == []
    assert in_toml(tools)["mcp_servers"] == {"shop": THEIRS}


def test_only_a_declared_mcp_server_is_added(tools):
    tools.section(python=LSP)
    for name in ("python", "absent"):
        result = tools.mcp("add", name)
        assert result.code != 0 and name in result.err
    assert not tools.home(JSON_FILE).exists()


def test_list_names_sources_agents_and_roles(tools):
    tools.extension_gives(shop=mcp(roles=["tester"]))
    tools.module_gives(metrics=mcp(), broken={"kind": "mcp"})
    tools.section(python=LSP)
    tools.files("add", "shop")
    tools.home(TOML_FILE).unlink()
    result = tools.mcp("list")
    assert result.code == 0, result.err
    assert sorted(json.loads(result.out)["servers"], key=lambda entry: entry["name"]) == [
        {"name": "metrics", "kind": "mcp", "source": "observability", "agents": [], "roles": []},
        {"name": "python", "kind": "lsp", "source": "config", "agents": [], "roles": []},
        {"name": "shop", "kind": "mcp", "source": "tools.fake", "agents": ["fake"], "roles": ["tester"]},
    ]


def test_role_gets_only_its_mcp_servers(tools):
    tools.manifest("agents.fake", requires=["tools.role-servers"])
    tools.extension_gives(shop=mcp(roles=["tester"]), code=mcp(roles=["developer"]), python=LSP)
    tools.section(docs=mcp())
    result = tools.ah("call", "tools.role-servers", input='{"role": "tester"}', env={"AH_EXTENSION": "agents.fake"})
    assert result.code == 0, result.err
    assert set(json.loads(result.out)["data"]) == {"shop", "docs"}


def test_doctor_names_a_server_an_agent_lacks(tools):
    tools.section(shop=mcp(), python=LSP)
    assert "shop" in "".join(findings(tools))
    tools.files("add", "shop")
    assert not findings(tools)


def test_doctor_names_sources_without_usable_servers(tools):
    tools.reply("tools.fake", "servers", {"status": "error", "cause": "no host"})
    tools.module_gives(broken={"kind": "mcp"})
    found = findings(tools)
    assert [source for source in ("tools.fake", "observability") for line in found if source in line] == ["tools.fake", "observability"]
