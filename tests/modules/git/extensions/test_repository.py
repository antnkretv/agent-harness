"""Branches, tags, files, setup and doctor checks of the git contract, the same on every hosting."""

import json
import shutil

import pytest

from core.lib import yaml
from tests.modules.git.extensions.products import HEAD, OTHER

FILE = {"branch": "release/1.2.0", "path": "src/package.json", "content": '{"version": "1.2.0"}\n', "message": "chore(release): 1.2.0"}


def test_branch_of_an_earlier_run_is_taken(hosting):
    hosting.done("create-branch", name="release/1.2.0", sha=OTHER)
    hosting.done("create-branch", name="release/1.2.0", sha=HEAD)
    assert hosting.server.branches["release/1.2.0"] == OTHER


# Чужой коммит под тегом выпуска ушел бы в деплой.
def test_tag_stands_on_its_commit_only(hosting):
    for given in ({"name": "v1.2.0"}, {"name": "v1.3.0", "message": "Release"}):
        hosting.repeated("create-tag", **given, sha=HEAD)
        assert not hosting.written("create-tag", **given, sha=HEAD)
        assert hosting.status("create-tag", **given, sha=OTHER) == "error"
    assert set(hosting.server.tags) == {"v1.2.0", "v1.3.0"}


def test_file_is_created_updated_and_not_committed_twice(hosting):
    key = FILE["branch"], FILE["path"]
    commit = hosting.repeated("write-file", **FILE)["commit"]
    assert (hosting.server.files[key], hosting.server.commits[key]) == (FILE["content"], commit)
    assert hosting.server.messages == ["chore(release): 1.2.0\n\nTask-Branch: release/1.2.0"]
    assert not hosting.written("write-file", **FILE)
    assert hosting.done("write-file", **{**FILE, "content": "{}"})["commit"] == hosting.server.commits[key] != commit


def test_address_of_a_line_needs_no_server(hosting):
    hosting.server.down = True
    url = hosting.done("file-url", path="docs/a b.md", ref="release/1.2.0", line=7)["url"]
    # Готовую страницу Markdown GitHub показывает без строк.
    plain = {"github": "?plain=1", "gitlab": ""}[hosting.server.settings["use"]]
    assert url.startswith(f"{hosting.url}/acme/shop/") and url.endswith(f"/blob/release/1.2.0/docs/a%20b.md{plain}#L7")
    assert hosting.done("file-url", path="README.md")["url"].endswith("/blob/main/README.md")


def test_project_is_known_by_origin(hosting):
    hosting.git("remote", "set-url", "origin", "git@127.0.0.1:acme/shop.git")
    hosting.config({"git": {"path": None, "use": hosting.server.settings["use"], "url": hosting.url}})
    assert hosting.done("file-url", path="README.md")["url"].startswith(f"{hosting.url}/acme/shop/")


# Токен своего сервера ушел бы на общий.
def test_server_that_is_not_the_one_of_origin_gets_no_request(hosting):
    use = hosting.server.settings["use"]
    hosting.git("remote", "set-url", "origin", "git@hub.example.com:acme/shop.git")
    hosting.config({"git": {"path": None, "use": use, "url": hosting.url}})
    result = hosting.call("get-change", number=12)
    assert result.code == 3 and "git.url" in result.err and {"github": "git.repo", "gitlab": "git.project"}[use] in result.err
    assert not hosting.server.tokens


@pytest.mark.parametrize("origin, url", [
    ("git@hub.example.com:acme/shop.git", "https://hub.example.com"),
    ("http://127.0.0.1:1/acme/shop.git", "http://127.0.0.1:1"),
    ("git@ssh.{use}.com:acme/shop.git", None),
    ("git@{use}.com-Work:acme/shop.git", None),   # псевдоним из настроек ssh
])
def test_setup_writes_the_server_of_origin(hosting, origin, url):
    use = hosting.server.settings["use"]
    hosting.config({"git": {"path": None, "use": use}})
    origin = origin.format(use=use)
    ssh = hosting.machine.home / "bin" / "ssh"
    ssh.write_text(f'#!/bin/sh\n[ "$3" = {use}.com-Work ] && echo "hostname {use}.com" || echo "hostname 10.0.0.5"\n', encoding="utf-8")
    ssh.chmod(0o755)
    hosting.git("remote", "set-url", "origin", origin)
    hosting.tokens = {}
    assert hosting.done("init", mode="project", answers={}, detected={"origin": origin})["config"] == ({"url": url} if url else {})


def test_setup_asks_who_serves_an_unknown_host(hosting):
    use = hosting.server.settings["use"]
    shutil.rmtree(hosting.root / ".ah")
    agent = hosting.root / ".ah" / "extensions" / "agents.fake"
    agent.parent.mkdir(parents=True)
    hosting.fake("agents.fake").rename(agent)
    hosting.git("remote", "set-url", "origin", "git@hub.example.org:acme/shop.git")
    assert hosting.ah("init", "--answer", "agents=fake").refused(2)
    result = hosting.ah("init", "--answer", "agents=fake", "--answer", f"git={use}")
    assert result.code in (0, 1), result.err
    config = yaml.load((hosting.root / ".ah/config.yaml").read_text(encoding="utf-8"))
    assert (config["git"], config["agents"]) == ({"use": use, "url": "https://hub.example.org"}, ["fake"])
    assert "git/commit-format" in config["checks"]


def test_setup_creates_the_label_once_and_only_in_the_mode_of_a_team(hosting):
    given = {"answers": {}, "detected": {}}
    assert not hosting.written("init", mode="local", **given)
    assert hosting.written("init", mode="project", **given)
    assert hosting.server.labels == ["ah"]
    assert not hosting.written("init", mode="project", **given)


def test_setup_goes_on_without_the_hosting(hosting):
    given = {"mode": "project", "answers": {}, "detected": {}}
    hosting.server.down = True
    assert hosting.done("init", **given)["findings"]
    hosting.tokens = {}
    assert hosting.done("init", **given)["findings"] == []


def test_state_of_branch_protection_is_advice(hosting):
    states = []
    for protection in (None, {"ci": True, "approval": False}, {"ci": True, "approval": True}):
        hosting.server.protection = protection
        [line] = hosting.finds("branch-protection")
        states.append(line)
    assert len(set(states)) == 3 and all("main" in line for line in states)


def test_token_that_cannot_write_is_a_finding(hosting):
    check = {"github": "token-scopes", "gitlab": "token-role"}[hosting.server.settings["use"]]
    assert not hosting.finds(check)
    hosting.server.role = "read"
    assert len(hosting.finds(check)) == 1
    hosting.server.down = True
    refused = hosting.finds("branch-protection") + hosting.finds(check)
    assert refused and not any("GET :" in line for line in refused)
    hosting.server.down = False
    hosting.tokens = {}
    assert "ah config set git.token" in json.dumps(hosting.finds(check))
