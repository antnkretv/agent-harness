"""Programs pinned by extensions: ah install, their place before PATH, ah doctor."""

import hashlib
import platform
import shlex
import shutil
import sys
import tarfile
import zipfile
from pathlib import Path

import pytest

from core.api import process
from tests.conftest import VERSION

SYSTEM = {"linux": "linux", "darwin": "macos", "win32": "windows"}[sys.platform]
MACHINE = {"x86_64": "x64", "amd64": "x64", "aarch64": "arm64", "arm64": "arm64"}[platform.machine().lower()]
HERE = f"{SYSTEM}-{MACHINE}"
ELSEWHERE = "windows-x64" if SYSTEM != "windows" else "linux-x64"


def script(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"#!/bin/sh\necho {text}\n", encoding="utf-8")
    path.chmod(0o755)


def pack(tree, archive):
    """Packs a directory and returns the checksum of the archive."""
    archive.parent.mkdir(parents=True, exist_ok=True)
    with tarfile.open(archive, "w:gz") as tar:
        tar.add(tree, tree.name)
    return hashlib.sha256(archive.read_bytes()).hexdigest()


@pytest.fixture
def archive(tmp_path):
    """Archive with checker 1.2.0 and a program that must not replace the one of the machine."""
    tree = tmp_path / "checker-dist"
    script(tree / "bin" / "checker", "pinned")
    script(tree / "bin" / "python3", "foreign")
    file = tmp_path / "source" / "checker-1.2.0.tar.gz"
    return file, pack(tree, file)


@pytest.fixture
def pinned(archive):
    """Declaration of checker in extension.json."""
    file, checksum = archive
    url = file.as_uri().replace("1.2.0", "{version}")
    return {"version": "1.2.0", "archives": {HERE: {"url": url, "sha256": checksum}}}


@pytest.fixture
def mirror(project, cached, tmp_path):
    """Mirror with the release that lock.json pins."""
    directory = tmp_path / "mirror"
    checksum = pack(cached, directory / "download" / f"v{VERSION}" / f"agent-harness-{VERSION}.tar.gz")
    project.lock(sha256=checksum)
    project.machine.write_config({"mirror": directory.as_uri()})
    return directory


@pytest.fixture
def installed(project, mirror):
    """Project whose release is in the cache, and the machine has checker of another version in PATH."""
    assert project.ah("install").code == 0
    project.machine.config.unlink()
    script(project.machine.home / "bin" / "checker", "other")
    project.config({"checks": {"project/check": {"run": "checker && python3 -c 'print(1)'; exit 1", "format": "lines"}}})
    return project


def places(project):
    return sorted(path.name for path in (project.machine.cache / "tools").glob("*/*"))


def test_pinned_program_is_found_before_path_and_its_neighbours_are_not(installed, in_project, pinned):
    installed.manifest("hub.fake", tools={"checker": pinned})
    result = installed.ah("install")
    assert result.code == 0, result.err
    lines = installed.ah("gate").lines()
    assert ["pinned" in lines[0], "1" in lines[1], len(lines)] == [True, True, 2]
    assert process.run(["checker"])["output"] == process.run("checker")["output"] == "pinned\n"


def test_install_is_finished_by_the_pinned_release(project, cached, request):
    text = cached / "core" / "messages.env"
    text.write_text(text.read_text(encoding="utf-8").replace("is installed'", "is installed by itself'"), encoding="utf-8")
    request.getfixturevalue("mirror")
    assert "by itself" in project.ah("install").out


def test_program_from_a_zip_archive_can_be_run(installed, archive, tmp_path):
    file = Path(shutil.make_archive(str(tmp_path / "checker"), "zip", tmp_path, "checker-dist"))
    checksum = hashlib.sha256(file.read_bytes()).hexdigest()
    installed.manifest("hub.fake", tools={"checker": {"version": "1.2.0", "archives": {
        HERE: {"url": file.as_uri(), "sha256": checksum}}}})
    assert installed.ah("install").code == 0
    assert "pinned" in installed.ah("gate").lines()[0]


def test_program_of_a_package_manager_is_installed_whole_or_not_at_all(installed, archive):
    copy = f"tar -xzf {shlex.quote(str(archive[0]))} --strip-components=1"
    installed.manifest("hub.fake", tools={"checker": {"version": "1.2.0", "install": f"{copy} && exit 5"}})
    result = installed.ah("install")
    assert result.refused(3) and "checker" in result.err
    assert places(installed) == []
    installed.manifest("hub.fake", tools={"checker": {"version": "1.2.0", "install": f"{copy} && test {{version}} = 1.2.0"}})
    assert installed.ah("install").code == 0
    assert "pinned" in installed.ah("gate").lines()[0]


def test_wrong_sum_leaves_nothing_in_the_cache(installed, pinned):
    pinned["archives"][HERE]["sha256"] = "f" * 64
    installed.manifest("hub.fake", tools={"checker": pinned})
    assert installed.ah("install").refused(3)
    assert places(installed) == []


def test_installed_program_is_not_downloaded_again(installed, archive, pinned):
    installed.manifest("hub.fake", tools={"checker": pinned})
    assert installed.ah("install").code == 0
    assert places(installed) == ["1.2.0"]
    archive[0].unlink()
    assert installed.ah("install").code == 0


@pytest.mark.parametrize("declared", [
    {"version": "<pin>", "install": "true"},
    {"version": "1.0"},
    {"version": "1.0", "archives": {ELSEWHERE: {"url": "https://example.com/x.zip", "sha256": "0" * 64}}},
], ids=["no version", "no source", "other platform"])
def test_program_without_a_pin_is_named_and_does_not_stop_the_others(installed, pinned, declared):
    installed.manifest("hub.fake", tools={"unready": declared, "checker": pinned})
    result = installed.ah("install")
    assert result.refused(3)
    assert "unready" in result.err and "hub.fake" in result.err
    assert "pinned" in installed.ah("gate").lines()[0]


def test_unreadable_archive_is_named_and_does_not_stop_the_others(installed, pinned, tmp_path):
    file = tmp_path / "locked.zip"
    with zipfile.ZipFile(file, "w") as archive:
        archive.writestr("locked", "text")
    data = bytearray(file.read_bytes())
    # Признак шифрования в заголовке файла и в оглавлении архива.
    data[6] = data[data.index(b"PK\x01\x02") + 8] = 1
    file.write_bytes(data)
    installed.manifest("hub.fake", tools={"locked": {"version": "1.0", "archives": {
        HERE: {"url": file.as_uri(), "sha256": hashlib.sha256(data).hexdigest()}}}, "checker": pinned})
    result = installed.ah("install")
    assert result.refused(3) and "locked of hub.fake" in result.err
    assert places(installed) == ["1.2.0"]


def test_doctor_and_missing_look_for_the_pinned_version(installed, in_project, pinned):
    installed.manifest("hub.fake", tools={"checker": pinned})
    assert process.missing("checker") == "checker"
    assert any("checker" in line and "ah install" in line for line in installed.ah("doctor").lines())
    assert installed.ah("install").code == 0
    assert process.missing("checker") is None
    assert "core/gate-tools" not in installed.ah("doctor").findings()
    installed.manifest("hub.fake", tools={"checker": {"version": "1.3.0"}})
    assert process.missing("checker") == "checker"
    assert "core/gate-tools" in installed.ah("doctor").findings()


def test_same_version_from_another_source_is_installed_again(installed, tmp_path, pinned):
    installed.manifest("hub.fake", tools={"checker": pinned})
    assert installed.ah("install").code == 0
    script(tmp_path / "second" / "checker", "fixed")
    file = tmp_path / "second.tar.gz"
    pinned["archives"][HERE] = {"sha256": pack(tmp_path / "second", file), "url": file.as_uri()}
    installed.manifest("hub.fake", tools={"checker": pinned})
    assert "core/gate-tools" in installed.ah("doctor").findings()
    assert installed.ah("install").code == 0
    assert "fixed" in installed.ah("gate").lines()[0]


def test_gate_runs_the_version_of_its_own_extension(installed):
    for name, version in (("bots.fake", "1.0"), ("hub.fake", "2.0")):
        command = "printf '#!/bin/sh\\necho {version}\\n' > checker && chmod +x checker"
        installed.manifest(name, tools={"checker": {"version": version, "install": command}},
                           gates={"own": {"run": "checker; exit 1", "format": "lines"}})
    installed.config({"checks": {"bots.fake/own": {}, "hub.fake/own": {}}})
    assert installed.ah("install").code == 0
    assert [line.rpartition(" ")[2] for line in installed.ah("gate").lines()] == ["1.0", "2.0"]


def test_install_command_does_not_see_secrets(installed):
    command = "test -z \"$AH_FAKE_TOKEN\" && printf '#!/bin/sh\\n' > checker && chmod +x checker"
    installed.manifest("bots.fake", tools={"checker": {"version": "1.0", "install": command}})
    result = installed.ah("install", env={"AH_FAKE_TOKEN": "secret"})
    assert result.code == 0, result.err


def test_mirror_replaces_the_address_of_a_program(project, mirror, archive, pinned):
    target = mirror / "tools" / "checker" / "1.2.0" / archive[0].name
    target.parent.mkdir(parents=True)
    archive[0].rename(target)
    project.manifest("hub.fake", tools={"checker": pinned})
    assert project.ah("install").code == 0
    assert places(project) == ["1.2.0"]
