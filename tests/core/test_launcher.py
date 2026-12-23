"""Launcher: release from lock.json in the machine cache, kit.json and lock.json schemas, ah install."""

import json
import shutil
import sys

import pytest

SYSTEM = {"linux": "linux", "darwin": "macos", "win32": "windows"}.get(sys.platform, sys.platform)


def test_lock_is_found_from_a_subdirectory(project, kit):
    sub = project.root / "a" / "b" / "c"
    sub.mkdir(parents=True)
    result = project.machine.ah("version", cwd=sub)
    assert result.code == 0
    assert kit["version"] in result.out


def test_release_missing_in_cache_refuses_with_install_hint(project):
    project.lock(kit="9.9.9")
    result = project.ah("unit", "next")
    assert result.refused(3)
    assert "9.9.9" in result.err and "ah install" in result.err


@pytest.mark.parametrize("lock", [
    {"kit": "2.0"},
    {"sha256": "abc"},
    {"schema": 1},
    {"schema": None},
    {"extra": True},
])
def test_lock_outside_schema_is_invalid_configuration(project, lock):
    fields = {"kit": "2.0.0", "sha256": "0" * 64, "schema": 2, **lock}
    project.write(".ah/lock.json", json.dumps({k: v for k, v in fields.items() if v is not None}))
    assert project.ah("gate").refused(2)


@pytest.mark.parametrize("kit_json", [
    {"python": ">=99.0"},
    {"python": "3.11"},
    {"python": None},
    {"platforms": None},
    {"platforms": sorted({"linux", "macos", "windows"} - {SYSTEM})},
])
def test_cached_release_with_unusable_kit_json_cannot_run(project, kit, kit_json):
    release = project.machine.cache / "kit" / "7.7.7"
    shutil.copytree(project.machine.cache / "kit" / kit["version"], release)
    fields = {**kit, "version": "7.7.7", **kit_json}
    (release / "kit.json").write_text(json.dumps({k: v for k, v in fields.items() if v is not None}), encoding="utf-8")
    project.lock(kit="7.7.7")
    assert project.ah("unit", "next").refused(3)


@pytest.mark.parametrize("declaration, change", [
    ("core/commands.json", {"unknown-key": 1}), ("unit/commands.json", {"unknown-key": 1}),
    ("modules/hub/module.json", {"required": "yes"}),
], ids=["core/commands.json", "unit/commands.json", "modules/hub/module.json"])
def test_cached_release_with_declaration_outside_schema_cannot_run(project, cached, declaration, change):
    path = cached / declaration
    path.write_text(json.dumps({**json.loads(path.read_text(encoding="utf-8")), **change}), encoding="utf-8")
    assert project.ah("unit", "next").refused(3)


def test_module_named_as_a_part_command_makes_the_release_unusable(project, kit):
    modules = project.machine.cache / "kit" / kit["version"] / "modules"
    shutil.copytree(modules / "board", modules / "unit")
    result = project.ah("show", "config")
    assert result.refused(3)
    assert "modules/unit/module.json" in result.err


def test_install_without_release_source_cannot_check_now(project, tmp_path):
    project.lock(kit="9.9.9")
    project.machine.offline(tmp_path)
    assert project.ah("install").refused(3)
    assert not (project.machine.cache / "kit" / "9.9.9").exists()


def test_install_with_invalid_lock_is_invalid_configuration(project):
    project.write(".ah/lock.json", "{}")
    assert project.ah("install").refused(2)
