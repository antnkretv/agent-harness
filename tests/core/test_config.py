"""core.api.config, config.schema.json, three config layers, ah config set and ah show config."""

import stat

import pytest

from core.api import config
from core.api.types import ConfigError, SecretMissing
from tests.conftest import write_extension

TOKEN = {"secrets": {"AH_FAKE_TOKEN": "from-file"}}


def test_mode_is_project_when_ah_is_tracked(in_project):
    assert config.mode() == "project"


def test_mode_is_local_when_ah_is_in_git_exclude(in_project):
    exclude = in_project.root / ".git" / "info" / "exclude"
    exclude.write_text(exclude.read_text(encoding="utf-8") + "\n.ah/\n", encoding="utf-8")
    assert config.mode() == "local"


def test_get_returns_owner_default(in_project):
    assert config.get("unit.limits.size") == 3
    assert config.source("unit.limits.size")["source"] == "default"


def test_get_returns_extension_setting_by_module_key(in_project):
    assert config.get("hub.host") == "hub.example.com"


def test_project_layer_overrides_default(in_project):
    in_project.config({"unit": {"limits": {"size": 5}}})
    assert config.source("unit.limits.size") == {
        "value": 5, "source": "project", "file": str(in_project.root / ".ah" / "config.yaml")}


def test_machine_layer_is_read(in_project):
    in_project.machine.write_config({"language": "ru"})
    assert config.source("language") == {"value": "ru", "source": "machine", "file": str(in_project.machine.config)}


def test_local_layer_overrides_project_and_machine(in_project):
    in_project.machine.write_config({"language": "ru"})
    in_project.config({"language": "en"})
    in_project.local_config({"language": "de"})
    sourced = config.source("language")
    assert (sourced["value"], sourced["source"]) == ("de", "local")


def test_stricter_setting_may_tighten_in_local_layer(in_project):
    in_project.local_config({"unit": {"limits": {"size": 2}}})
    assert config.get("unit.limits.size") == 2


def test_secret_comes_from_environment(in_project, monkeypatch):
    monkeypatch.setenv("AH_FAKE_TOKEN", "s3cret")
    assert config.settings("hub.fake")["token"] == "s3cret"
    assert config.source("hub.token")["source"] == "env"


def test_secret_comes_from_machine_secrets_section(in_project):
    in_project.machine.write_config(TOKEN)
    assert config.settings("hub.fake")["token"] == "from-file"


def test_project_secret_overrides_machine_secret(in_project):
    in_project.machine.write_config({"secrets": {"AH_FAKE_TOKEN": "all",
                                                 "projects": {str(in_project.root): {"AH_FAKE_TOKEN": "this"}}}})
    assert config.settings("hub.fake")["token"] == "this"


def test_environment_overrides_machine_secret(in_project, monkeypatch):
    in_project.machine.write_config(TOKEN)
    monkeypatch.setenv("AH_FAKE_TOKEN", "from-env")
    assert config.settings("hub.fake")["token"] == "from-env"


def test_required_secret_missing_raises(in_project):
    in_project.manifest("hub.fake", settings={"token": {"required": True}})
    with pytest.raises(SecretMissing):
        config.settings("hub.fake")


def test_settings_are_given_only_to_their_owner(in_project, monkeypatch):
    monkeypatch.setenv("AH_FAKE_TOKEN", "s3cret")
    assert "token" not in config.settings("bots.fake")


def test_effective_lists_every_value_with_source(in_project):
    effective = config.effective()
    assert effective["unit.limits.size"]["source"] == "default"
    assert effective["hub.host"]["value"] == "hub.example.com"


@pytest.mark.parametrize("extra", [
    {"unit": {"limits": {"size": 0}}},
    {"unit": {"unknown": 1}},
    {"checks": {"project/lint": {"run": "make"}}},
])
def test_config_outside_schema_raises(in_project, extra):
    in_project.config(extra)
    with pytest.raises(ConfigError):
        config.get("unit.limits.size")


@pytest.mark.parametrize("extra", [{"mirror": "https://example.com"}, TOKEN])
def test_machine_only_setting_in_project_layer_raises(in_project, extra):
    in_project.config(extra)
    with pytest.raises(ConfigError):
        config.effective()


@pytest.mark.parametrize("data", [
    {"base": "other"}, {"hub": {"titleMax": 5}}, {"unit": {"limits": {"size": 4}}},
])
def test_personal_layer_may_not_change_what_belongs_to_the_project(project, data):
    project.local_config(data)
    assert "core/layers" in project.ah("doctor").findings()
    assert project.ah("gate").refused(2)


def test_extensions_of_a_merging_module_add_up_over_the_layers(in_project):
    in_project.local_config({"bots": "plain"})
    assert set(config.extensions("bots")) == {"bots.fake", "bots.plain"}


def test_section_of_a_module_replaces_the_one_of_the_lower_layer(in_project):
    other = in_project.fake("board.other")
    write_extension(other, {"id": "board.other", "implements": "board", "description": "Other board"})
    in_project.config({"board": {"path": str(other)}})
    in_project.local_config({"board": "paper"})
    assert set(config.extensions("board")) == {"board.paper"}


def test_schema_version_must_match(in_project):
    in_project.config({"schema": 1})
    with pytest.raises(ConfigError):
        config.effective()


def test_invalid_config_is_exit_code_2_on_cli(project):
    project.config({"unit": {"limits": {"size": 0}}})
    assert project.ah("show", "config").refused(2)


def test_config_set_writes_local_layer(project):
    assert project.ah("config", "set", "language", "de").code == 0
    assert "de" in (project.root / ".ah" / "config.local.yaml").read_text(encoding="utf-8")
    assert "de" not in (project.root / ".ah" / "config.yaml").read_text(encoding="utf-8")


def test_config_set_machine_writes_machine_file_with_owner_only_rights(project):
    assert project.ah("config", "set", "language", "ru", "--machine").code == 0
    text = project.machine.config.read_text(encoding="utf-8")
    assert "language" in text and "ru" in text
    assert stat.S_IMODE(project.machine.config.stat().st_mode) == 0o600


def test_config_set_secret_reads_value_from_input_into_machine_secrets(project):
    result = project.ah("config", "set", "hub.token", input="s3cret\n")
    assert result.code == 0
    assert "s3cret" not in result.out + result.err
    text = project.machine.config.read_text(encoding="utf-8")
    assert "AH_FAKE_TOKEN" in text and "s3cret" in text
    assert stat.S_IMODE(project.machine.config.stat().st_mode) == 0o600
    for layer in ("config.yaml", "config.local.yaml"):
        path = project.root / ".ah" / layer
        assert not path.exists() or "s3cret" not in path.read_text(encoding="utf-8")


def test_config_set_rejects_value_outside_schema(project):
    assert project.ah("config", "set", "unit.limits.size", "0").refused(2)


def test_config_set_machine_rejects_secret(project):
    assert project.ah("config", "set", "hub.token", "x", "--machine").refused(2)


def test_show_config_prints_sources_and_hides_secrets(project):
    result = project.ah("show", "config", env={"AH_FAKE_TOKEN": "s3cret"})
    assert result.code == 0
    assert "s3cret" not in result.out
    line = next(line for line in result.lines() if "unit.limits.size" in line)
    assert line.split()[1:3] == ["3", "default"] or ("default" in line and " 3" in line)
