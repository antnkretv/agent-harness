"""Commands of the core in a project: settings owners of parts declare and what ah gate prints."""

import json
import shutil
import subprocess
import sys

import pytest
import yaml

from core.api import config
from core.lib.yaml import dump
from tests.conftest import KIT, VERSION, Project, write_extension

OWNERS = """\
from core.registry.declarations import Owner


def owners(registry, config):
    settings = {"flows.dev.rounds": {"type": "string"}, "flows.dev.wait": {"type": "integer"}}
    yield Owner("dev", "flow", registry.project_dir, {"labels": [], "always": [], "config": settings})
"""
SCHEMA = {"properties": {"flows": {"type": "object"}}}


def test_setting_keeps_the_type_its_owner_declares(project):
    release = project.machine.cache / "kit" / VERSION
    for path, text in {"kit.json": json.dumps({**KIT, "parts": ["unit"]}), "unit/definition/owners.py": OWNERS,
                       "unit/schemas/config.schema.json": json.dumps(SCHEMA)}.items():
        (release / path).parent.mkdir(parents=True, exist_ok=True)
        (release / path).write_text(text, encoding="utf-8")
    for name in ("rounds", "wait"):
        assert project.ah("config", "set", f"flows.dev.{name}", "4").code == 0
    written = yaml.safe_load((project.root / ".ah/config.local.yaml").read_text(encoding="utf-8"))
    assert written["flows"]["dev"] == {"rounds": "4", "wait": 4}


# Каталог удаляет сама оболочка, из которой идет команда.
def test_command_from_a_removed_directory_tells_where_to_go(project):
    gone = project.write("gone/.keep", "").parent
    done = subprocess.run(["sh", "-c", 'rm -r "$PWD" && exec "$@"', "sh", *project.machine.command("gate")], cwd=gone,
                          env=project.machine.env(), text=True, capture_output=True)
    assert done.returncode == 3
    assert "directory no longer exists" in done.stderr


# Якорь стоит у первого значения: без него остальные не читаются.
def test_equal_values_are_written_without_anchors():
    labels = {"on": ["ci"]}
    assert "&" not in dump({"checks": {"a/one": labels, "a/two": labels}})


def gate(project, code, format):
    project.write("tool.py", code)
    project.config({"checks": {"project/tool": {"run": f"{sys.executable} tool.py", "format": format}}})
    return project.ah("gate", "project/tool")


# С ненулевым кодом отчет мог оборваться.
@pytest.mark.parametrize("exit_code, code", [(0, 0), (2, 1)])
def test_advice_is_printed_and_does_not_fail_the_gate_of_a_command_that_has_passed(project, exit_code, code):
    result = {"ruleId": "t/one", "level": "note", "message": {"text": "could be shorter"}}
    report = {"version": "2.1.0", "runs": [{"tool": {"driver": {"name": "t"}}, "results": [result]}]}
    done = gate(project, f"print({json.dumps(report)!r})\nraise SystemExit({exit_code})", "sarif")
    assert done.code == code
    assert "could be shorter" in done.out


def test_failed_command_shows_the_end_of_its_output(project):
    done = gate(project, "print('passed ' * 500, 'FAILED test_last')\nraise SystemExit(1)", "exit-code")
    assert done.code == 1
    assert "FAILED test_last" in done.out


def init(bare, *names, **given):
    """Runs ah init of a project whose fake extensions are found by name and returns the config it wrote."""
    for name in names:
        target = bare.root / ".ah" / "extensions" / name
        target.parent.mkdir(parents=True, exist_ok=True)
        bare.fake(name).rename(target)
    result = bare.ah("init", *(arg for key, value in given.items() for arg in ("--answer", f"{key}={value}")))
    file = bare.root / ".ah/config.yaml"
    return result, yaml.safe_load(file.read_text(encoding="utf-8")) if file.exists() else {}


@pytest.fixture
def hosted(bare):
    """Project without .ah/ whose origin is on a host no extension knows."""
    bare.git("remote", "add", "origin", "git@code.example.org:acme/shop.git")
    return bare


def test_init_asks_who_hosts_an_origin_no_extension_knows(hosted):
    result, _ = init(hosted, "agents.fake", "git.fake", agents="fake")
    assert result.refused(2) and "--answer git=<" in result.err
    result, config = init(hosted, agents="fake", git="fake")
    assert result.code in (0, 1), result.err
    assert (config["git"], config["agents"], bool(config["checks"])) == ("fake", ["fake"], True)


def test_answer_replaces_an_origin_that_is_not_there(bare):
    result, config = init(bare, "agents.fake", "git.fake", agents="fake", git="fake")
    assert (config.get("git"), result.err) == ("fake", "")


def test_init_asks_for_a_module_only_when_its_product_is_not_seen(hosted):
    write_extension(hosted.fake("tracker.fake"), {"id": "tracker.fake", "implements": "tracker", "detect": {"files": ["board.txt"]}})
    result, _ = init(hosted, "agents.fake", "git.fake", "tracker.fake", agents="fake", git="fake", tracker="paper")
    assert result.refused(2) and "tracker must be one of" in result.err
    hosted.write("board.txt", "")
    _, config = init(hosted, agents="fake", git="fake")
    assert config["tracker"] == "fake"


def test_program_of_an_extension_waits_for_the_one_that_uses_it(project):
    program = project.machine.home / "bin" / "checker"
    project.machine.env()
    program.write_text("#!/bin/sh\n", encoding="utf-8")
    program.chmod(0o755)
    project.manifest("agents.fake", tools={"checker": {"version": "1", "install": "true", "usedBy": "tools.lsp"}})
    checks = {"project/check": {"run": "checker", "format": "exit-code"}}
    server = {"shop": {"kind": "mcp", "run": "shop"}}
    project.config({"checks": checks, "tools": server})
    assert not {"core/config", "core/gate-tools"} & project.ah("doctor").findings()
    project.config({"checks": checks, "tools": {**server, "lsp": {"use": "lsp"}}})
    found = project.ah("doctor").findings()
    assert "core/gate-tools" in found and "core/config" not in found


# Личный слой меняет и настройку расширения, и вид записи.
@pytest.mark.parametrize("bridge", [{"lsp": {"use": "lsp"}}, "lsp", ["lsp"]])
def test_last_layer_decides_what_stands_under_a_name(in_project, bridge):
    own = {"kind": "mcp", "run": "own"}
    in_project.config({"tools": bridge, "notify": {"engine/run.blocked": ["slack"], "slack": {"channel": "team"}}})
    in_project.local_config({"tools": {"lsp": own}, "notify": {"slack": {"use": "slack", "channel": "mine"}}})
    assert (config.settings("tools"), config.extensions("tools")) == ({"lsp": own}, {})
    assert config.settings("notify.slack")["channel"] == "mine"
    in_project.config({"tools": {"lsp": own, "bridge": own}})
    in_project.local_config({"tools": {"bridge": {"use": "lsp"}}})
    assert (config.settings("tools"), list(config.extensions("tools"))) == ({"lsp": own}, ["tools.lsp"])


SYNC = """\
import json


def sync(input):
    records = [{"path": "~/hooks.json", "kind": "entry", "key": "stop", "sha256": "0"}]
    return {"status": "success", "data": {"records": records, "findings": [{"ruleId": "agents/sync", "message": {
        "text": str(len(input.get("others", [])))}}]}}
"""


def test_sync_gets_the_records_of_other_projects_that_use_the_kit(project, tmp_path):
    actions = project.machine.cache / "kit" / VERSION / "modules/agents/actions"
    actions.mkdir(exist_ok=True)
    (actions / "sync.py").write_text(SYNC, encoding="utf-8")
    other = Project(tmp_path / "other", project.machine)
    shutil.copytree(project.root, other.root)
    others = [one.ah("sync").out.split()[-1] for one in (project, other, project)]
    shutil.rmtree(other.root / ".ah")
    assert [*others, project.ah("sync", "--remove").out.split()[-1]] == ["0", "1", "1", "0"]


# Так Python кодирует канал в Windows: кодировкой системы, где кириллицы может не быть.
def test_text_goes_through_pipes_in_utf8(project):
    project.write("tool.py", 'print("Заметка")\n')
    project.config({"checks": {"project/tool": {"run": f"{sys.executable} tool.py", "format": "lines"}}})
    found = project.ah("gate", "project/tool", env={"PYTHONIOENCODING": "cp1252"})
    assert found.code == 1 and "Заметка" in found.out, found.err
