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


@pytest.mark.parametrize("title, version", [("feat(api): Add notes", "1.3.0"), ("fix: Keep notes", "1.2.1")])
def test_version_follows_the_last_release_and_the_commits_after_it(released, title, version):
    head = released.pushed_by_colleague("main", "notes.txt", message=title)
    assert released.done("next-version", kind="release") == {"version": version, "tag": f"v{version}", "fromSha": head}


def test_hotfix_takes_a_version_when_its_branch_has_the_fix(released):
    assert "already exists" in released.call("next-version", kind="hotfix", version="1.2.0").out
    asked = {"kind": "hotfix", "versionFile": "setup.cfg", "versionField": r"version = (\S+)"}
    absent = released.call("next-version", **asked)
    released.git("push", "-q", "origin", "v1.2.0^{commit}:refs/heads/hotfix/1.2.1")
    unfixed = released.call("next-version", **asked)
    assert [(result.code, "hotfix/1.2.1" in result.out + result.err) for result in (absent, unfixed)] == [(1, True)] * 2
    fixed = (released.root / "setup.cfg").read_text(encoding="utf-8") + "license = MIT\n"
    released.pushed_by_colleague("hotfix/1.2.1", "setup.cfg", fixed, "Fix by hand")
    assert released.done("next-version", **asked) == {
        "version": "1.2.1", "tag": "v1.2.1", "fromSha": released.sha("v1.2.0"), "content": fixed.replace("1.2.0", "1.2.1")}


def test_version_of_a_human_is_taken_unless_its_tag_exists(released):
    assert released.done("next-version", kind="release", version="2.0.0")["tag"] == "v2.0.0"
    taken = released.call("next-version", kind="release", version="1.2.0")
    assert (taken.code, json.loads(taken.out)["status"]) == (1, "failure")   # с error запуск встал бы и советовал resume


def test_refusal_names_what_to_give(released):
    assert "one group" in released.call("next-version", kind="release", versionFile="setup.cfg", versionField="metadata.version").err
    released.git("push", "-q", "origin", ":refs/tags/v1.2.0")
    unnamed = released.call("next-version", kind="release")
    assert (unnamed.code, "--version" in unnamed.out) == (1, True)   # и здесь resume версию не примет


def test_repeated_release_keeps_the_version_file_of_its_branch(released):
    released.git("push", "-q", "origin", "main:refs/heads/release/2.0.0")
    fixed = (released.root / "setup.cfg").read_text(encoding="utf-8") + "license = MIT\n"
    released.pushed_by_colleague("release/2.0.0", "setup.cfg", fixed)
    found = released.done("next-version", kind="release", version="2.0.0", versionFile="setup.cfg", versionField=r"version = (\S+)")
    assert (found["content"], found["fromSha"]) == (fixed.replace("1.2.0", "2.0.0"), released.sha("main"))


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
    released.git("switch", "-q", "main")   # задание CI стоит на ветке по умолчанию
    assert released.done("next-version", kind="prerelease", branch="release/2.0.0") == second
    assert released.refuses("next-version", kind="prerelease", branch="main")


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
