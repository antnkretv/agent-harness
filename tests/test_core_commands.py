"""Commands of the core in a project: settings owners of parts declare and what ah gate prints."""

import json
import sys

import yaml

from tests.conftest import KIT, VERSION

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


def gate(project, code, format):
    project.write("tool.py", code)
    project.config({"checks": {"project/tool": {"run": f"{sys.executable} tool.py", "format": format}}})
    return project.ah("gate", "project/tool")


def test_advice_is_printed_and_does_not_fail_the_gate(project):
    result = {"ruleId": "t/one", "level": "note", "message": {"text": "could be shorter"}}
    report = {"version": "2.1.0", "runs": [{"tool": {"driver": {"name": "t"}}, "results": [result]}]}
    done = gate(project, f"print({json.dumps(report)!r})", "sarif")
    assert done.code == 0
    assert "could be shorter" in done.out


def test_failed_command_shows_the_end_of_its_output(project):
    done = gate(project, "print('passed ' * 500, 'FAILED test_last')\nraise SystemExit(1)", "exit-code")
    assert done.code == 1
    assert "FAILED test_last" in done.out


def test_failed_command_without_output_leaves_no_empty_place(project):
    done = gate(project, "raise SystemExit(5)", "exit-code")
    assert "5" in done.out
    assert not done.out.rstrip().endswith(":")
