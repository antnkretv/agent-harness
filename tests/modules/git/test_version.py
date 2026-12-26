"""git.next-version and git.write-version: the number of a release and its file."""

import json

import pytest


@pytest.fixture
def released(repo):
    """Project whose last release is v1.2.0, with a version in a nested field and in a line."""
    repo.write("app.json", '{\n    "version": "0",\n    "app": {"version": "1.2.0", "list": [1, 2]}\n}\n')
    repo.write("setup.cfg", "[metadata]\nname = app\nversion = 1.2.0\n")
    repo.commit("feat: App")
    repo.git("tag", "v1.2.0")
    repo.git("tag", "v1.3.0-rc.4")
    repo.git("push", "-q", "origin", "main", "--tags")
    return repo


@pytest.mark.parametrize("title, kind, version", [
    ("feat(api): Add notes", "release", "1.3.0"), ("fix: Keep notes", "release", "1.2.1"), ("feat: Add notes", "hotfix", "1.2.1"),
])
def test_version_follows_the_last_release_and_the_commits_after_it(released, title, kind, version):
    head = released.pushed_by_colleague("main", "notes.txt", message=title)
    found = released.done("next-version", kind=kind)
    assert (found["version"], found["tag"]) == (version, f"v{version}")
    assert "content" not in found
    if kind == "release":
        assert found["fromSha"] == head


def test_version_of_a_human_is_taken_unless_its_tag_exists(released):
    assert released.done("next-version", kind="release", version="2.0.0")["tag"] == "v2.0.0"
    assert released.refuses("next-version", kind="release", version="1.2.0")


def test_prerelease_numbers_heads_of_the_release_branch(released):
    released.git("switch", "-qc", "release/2.0.0")
    released.git("push", "-q", "origin", "release/2.0.0")
    first = released.done("next-version", kind="prerelease")
    assert first == {"version": "2.0.0-rc.1", "tag": "v2.0.0-rc.1", "fromSha": released.sha()}
    released.git("push", "-q", "origin", f"{first['fromSha']}:refs/tags/{first['tag']}")
    assert released.done("next-version", kind="prerelease") == first
    head = released.pushed_by_colleague("release/2.0.0", "fix.txt")
    second = released.done("next-version", kind="prerelease")
    assert (second["version"], second["fromSha"]) == ("2.0.0-rc.2", head)


@pytest.mark.parametrize("file, field", [("app.json", "app.version"), ("setup.cfg", r"version = (\S+)")])
def test_only_the_version_changes_in_the_file(released, file, field):
    text = (released.root / file).read_text(encoding="utf-8")
    found = released.done("next-version", kind="release", version="2.0.0", versionFile=file, versionField=field)
    assert found["content"] == text.replace("1.2.0", "2.0.0")
    assert (released.root / file).read_text(encoding="utf-8") == text


def test_version_is_written_with_one_commit(released):
    released.git("switch", "-qc", "release/2.0.0")
    released.write("draft.txt", "not a part of the release\n")
    before = released.sha()
    done = released.done("write-version", versionFile="app.json", versionField="app.version", version="2.0.0")
    assert (done["commit"], released.sha("HEAD^")) == (released.sha(), before)
    assert json.loads(released.git("show", "HEAD:app.json"))["app"]["version"] == "2.0.0"
    assert released.git("show", "--format=", "--name-only", "HEAD").split() == ["app.json"]
    assert released.done("write-version", versionFile="app.json", versionField="app.version", version="2.0.0") == done
    assert released.sha() == done["commit"]
