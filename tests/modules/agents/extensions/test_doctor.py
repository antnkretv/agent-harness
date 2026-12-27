"""Doctor checks of the versions of the built-in agents."""

import pytest

from tests.modules.agents.extensions.conftest import program


def findings(built, version):
    lines = built.ah("doctor", env={"FAKE_VERSION": version}).lines()
    return [line for line in lines if "agents/version" in line]


def test_version_older_than_the_supported_one_is_finding(built):
    assert not findings(built, "")   # программы нет: агент работает и без CLI
    program(built, built.dialect.cli)
    supported, old = built.dialect.versions
    assert not findings(built, supported)
    [line] = findings(built, old)
    assert old.split()[-1 if built.dialect.name == "codex" else 0].split("-")[0] in line


@pytest.mark.parametrize("dialect", ["cursor"], indirect=True)
def test_version_that_cannot_be_read_is_finding(built):
    program(built, built.dialect.cli)
    assert findings(built, "unknown")


# Запись версий своего расширения проверка может не понять, но остальных агентов сверяет.
def test_versions_of_a_project_agent_do_not_stop_the_check(built):
    program(built, built.dialect.cli)
    program(built, "fake-agent")
    built.manifest("agents.fake", versions="1.x")
    built.config({"agents": [{"path": str(built.fake("agents.fake"))}, built.dialect.name]})
    first, second = findings(built, built.dialect.versions[1])
    assert "agents.fake" in first and f"agents.{built.dialect.name}" in second
