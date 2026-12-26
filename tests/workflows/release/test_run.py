"""Runs of the release workflow on stubs of the modules: a release, a prerelease, a hotfix and a rollback."""

import re
import shlex
import shutil
from typing import Any

import pytest

from tests.conftest import Project
from tests.workflows.conftest import WorkflowProject

HEAD, FIXED = "a" * 40, "b" * 40
CHANGE = {"number": 5, "url": "https://x/5", "state": "open", "draft": True, "labels": [], "base": "main", "head": "release/1.3.0",
          "headSha": HEAD, "files": [], "body": "", "comments": [], "reviews": [], "threads": []}
FINDING = {"ruleId": "ci/build", "message": {"text": "Build is broken"}}
RED = {"state": "failure", "jobs": [{"name": "build", "state": "failure", "url": "https://x/job"}]}
ORDER = ("git.create-branch", "git.mark-ready", "git.merge", "environments.deploy", "git.create-tag")


class ReleaseProject(WorkflowProject):
    """Project with a stand prod whose versions the release workflow ships."""

    def version(self, version: str, sha: str, **fields: Any) -> None:
        """Sets the next version."""
        self.reply("git", "next-version", {"data": {"version": version, "tag": f"v{version}", "fromSha": sha, **fields}})


@pytest.fixture
def shipped(project: Project) -> ReleaseProject:
    """Project whose commit has the lock of the kit, with green checks and a stand that takes every version."""
    found = ReleaseProject(project.root, project.machine)
    found.stub("git", {"next-version": {}, "render-ref": {"name": "release/1.3.0"}})
    found.stub("environments", {"describe": {"name": "prod", "use": "environments.web", "modes": [], "url": ""},
                                 "deploy": {"url": "https://prod.x", "job": "77"}, "get-deploy": {"state": "success"}})
    found.hosting({
        "get-change": CHANGE, "open-change": {"number": 5, "url": "https://x/5", "created": True, "link": ""},
        "create-branch": {}, "create-tag": {}, "mark-ready": {}, "merge": {"sha": found.git("rev-parse", "HEAD").strip()}})
    found.config({
        "tracker": found.connect("tracker", {"find-or-create": {"issue": {"key": "8"}, "created": True, "reopened": False}}),
        "cicd": found.connect("cicd", {"get-checks": {"state": "success", "jobs": [{"name": "build", "state": "success", "url": "https://x/job"}]}}),
        "environments": {"prod": {"use": "web"}}, "workflows": {"release": {"settings": {"main": "stable"}}}})
    found.commit("modules")
    found.version("1.3.0", HEAD)
    return found


@pytest.mark.parametrize("kind", ["release", "hotfix"])
def test_version_is_merged_deployed_tagged_and_merged_back(shipped, kind):
    merged = shipped.git("rev-parse", "HEAD~1").strip()
    shipped.reply("git.fake", "merge", {"status": "success", "data": {"sha": merged}})
    shipped.tell("run", "release", "--kind", kind, "--environment", "prod")
    assert shipped.went(*ORDER) == ["git.create-branch", "git.mark-ready", "git.merge", "environments.deploy", "git.create-tag",
                                    "git.create-branch", "git.merge"]
    assert shipped.given("git.next-version")[0]["kind"] == kind
    assert [ref["kind"] for ref in shipped.given("git.render-ref")] == [f"{kind}-branch", "commit-title", "back-merge-branch", "commit-title"]
    assert shipped.given("environments.deploy") == [{"name": "prod", "mode": "release", "ref": "stable", "sha": merged, "version": "1.3.0"}]
    assert shipped.given("git.create-tag") == [{"name": "v1.3.0", "sha": merged}]
    opened = shipped.given("git.open-change")
    assert [change["base"] for change in opened] == ["stable", "main"]
    assert ["1.3.0" in change["slots"].get("Body", "") for change in opened] == [True, True]
    assert shipped.data("release/release.finished") == [{"version": "1.3.0", "tag": "v1.3.0", "prerelease": False, "change": 5}]
    assert shipped.events("engine/run.finished")


def test_prerelease_is_a_tag_on_the_release_branch(shipped):
    commit = shipped.git("rev-parse", "HEAD").strip()
    shipped.version("1.3.0-rc.1", commit)
    shipped.tell("run", "release", "--rc", "--branch", "release/1.3.0", "--environment", "prod")
    assert shipped.given("git.next-version")[0].items() >= {"kind": "prerelease", "branch": "release/1.3.0"}.items()
    assert shipped.went(*ORDER) == ["git.create-tag", "environments.deploy"]
    assert shipped.given("environments.deploy")[0].items() >= {"mode": "prerelease", "ref": "v1.3.0-rc.1", "sha": commit}.items()
    assert shipped.data("release/release.finished") == [{"version": "1.3.0-rc.1", "tag": "v1.3.0-rc.1", "prerelease": True, "change": 0}]


def test_red_checks_ask_for_a_fix_and_wait_for_a_new_head(shipped):
    shipped.reply("cicd.fake", "get-checks", {"status": "success", "data": RED})
    shipped.tell("run", "release")
    assert shipped.waited()[-1] == "checks.fixed"
    assert not shipped.went("git.mark-ready", "git.merge")
    assert shipped.data("release.checks/fix.requested") == [{"issue": "8", "base": "release/1.3.0", "version": "1.3.0"}]
    shipped.reply("cicd.fake", "get-checks", {"status": "success", "data": {"state": "success", "jobs": [
        {"name": "build", "state": "success", "url": "https://x/job"}]}})
    shipped.reply("git.fake", "get-change", {"status": "success", "data": {**CHANGE, "headSha": FIXED}})
    shipped.tell("next")
    assert shipped.given("git.merge")[0]["headSha"] == FIXED
    assert shipped.data("release/release.finished")


def test_failed_deploy_and_back_merge_go_on_after_resume(shipped):
    failure = {"status": "failure", "findings": [FINDING]}
    shipped.reply("environments", "deploy", failure)
    shipped.tell("run", "release", "--environment", "prod", code=1)
    assert not shipped.went("git.create-tag")
    shipped.reply("environments", "deploy", {"status": "success"})
    shipped.reply("git.fake", "merge", failure)
    shipped.tell("resume", code=1)
    assert shipped.went(*ORDER)[2:] == ["git.merge", "environments.deploy", "environments.deploy", "git.create-tag", "git.create-branch", "git.merge"]
    assert [(failed["version"], failed["step"]) for failed in shipped.data("release/release.failed")] == [
        ("1.3.0", "deploy.deploy"), ("1.3.0", "back-merge.merge")]
    assert all("Build is broken" in stopped["reason"] for stopped in shipped.data("engine/run.blocked"))
    # Конфликт человек решил в ветке PR, и голова у нее другая.
    shipped.reply("git.fake", "merge", {"status": "success", "data": {"sha": FIXED}})
    shipped.reply("git.fake", "get-change", {"status": "success", "data": {**CHANGE, "headSha": FIXED}})
    shipped.tell("resume")
    assert shipped.given("git.merge")[-1]["headSha"] == FIXED
    assert shipped.given("git.open-change")[-1]["number"] == 5
    assert shipped.data("release/release.finished")


# Журнал задания CI на машину не попадает: выпуск ведут дальше команды, которые называет причина остановки.
def test_release_that_has_failed_in_ci_goes_on_by_its_stages(shipped):
    shipped.reply("environments", "deploy", {"status": "failure", "findings": [FINDING]})
    shipped.unattended("release", {"environment": "prod"})
    [stopped] = shipped.data("engine/run.blocked")
    assert "Build is broken" in shipped.said.err and stopped["resume"] in shipped.said.err
    shutil.rmtree(shipped.root / ".ah" / "state")
    shipped.reply("environments", "deploy", {"status": "success"})
    commands = re.findall(r"ah workflow (run [^;]+)", stopped["resume"])
    assert [re.findall(r"--stage (\S+)", command) for command in commands] == [["deploy"], ["back-merge"], ["finished"]]
    for command in commands:
        shipped.tell(*shlex.split(command))
    assert shipped.data("release/release.finished") == [{"version": "1.3.0", "tag": "v1.3.0", "prerelease": False, "change": 5}]


# PR обратного слияния мог влить и человек, и без номера повтор открыл бы второй.
def test_back_merge_that_was_refused_in_ci_names_its_change(shipped):
    shipped.reply("git.fake", "merge", {"status": "error", "cause": "approval is required"})
    shipped.unattended("release", {"tag": "v1.3.0", "ref": HEAD}, stage="back-merge")
    [stopped] = shipped.data("engine/run.blocked")
    assert stopped["resume"] == f"ah workflow run release --stage back-merge --tag v1.3.0 --ref {HEAD} --back-merge 5"


def test_deploy_alone_names_the_flag_it_lacks(shipped):
    shipped.tell("run", "release", "--stage", "deploy", "--environment", "prod", "--version", "1.3.0", code=2)
    assert "--mode" in shipped.said.err


@pytest.mark.parametrize("args, mode", [((), "release"), (("--rc",), "prerelease")])
def test_environment_is_checked_before_the_first_change(shipped, args, mode):
    shipped.reply("environments", "describe", {"status": "failure", "findings": [FINDING]})
    shipped.tell("run", "release", "--environment", "prod", *args, code=1)
    assert shipped.given("environments.describe") == [{"name": "prod", "mode": mode}]
    assert not shipped.went("git.next-version", *ORDER)


ROLLBACK = ("run", "release", "--kind", "rollback", "--version", "1.2.0", "--environment", "prod")


# Тега старой версии в клоне может не быть: его ставят на хостинге.
@pytest.mark.parametrize("remote", [False, True], ids=["local tag", "tag of origin"])
def test_rollback_deploys_the_tag(shipped, remote, tmp_path):
    shipped.git("tag", "v1.2.0")
    if remote:
        shipped.git("init", "-q", "--bare", str(tmp_path / "origin.git"))
        shipped.git("remote", "add", "origin", str(tmp_path / "origin.git"))
        shipped.git("push", "-q", "origin", "main", "v1.2.0")
        shipped.git("tag", "-d", "v1.2.0")
    shipped.tell(*ROLLBACK)
    assert shipped.went(*ORDER) == ["environments.deploy"]
    assert shipped.given("environments.deploy")[0].items() >= {"mode": "rollback", "ref": "v1.2.0", "version": "1.2.0"}.items()
    assert shipped.data("release.deploy/rollback.finished") == [{"environment": "prod", "version": "1.2.0"}]
    assert not shipped.events("release/release.finished")


def test_version_older_than_the_kit_is_not_rolled_back_to(shipped):
    shipped.git("tag", "v1.2.0", shipped.git("rev-list", "--max-parents=0", "HEAD").strip())
    shipped.tell(*ROLLBACK, code=1)
    assert not shipped.went("environments.deploy")
    [failed] = shipped.data("release.deploy/rollback.failed")
    assert failed["version"] == "1.2.0" and ".ah/lock.json" in failed["reason"]


def test_version_the_project_does_not_have_stops_the_rollback(shipped):
    shipped.tell(*ROLLBACK, code=3)
    assert "v1.2.0" in shipped.data("engine/run.blocked")[0]["reason"]


# Шаг встал до правки, которая его пропускает: resume спрашивает условие снова.
def test_release_without_a_development_branch_ends_with_the_tag(shipped):
    shipped.reply("environments", "deploy", {"status": "failure", "findings": [FINDING]})
    shipped.tell("run", "release", "--environment", "prod", code=1)
    shipped.reply("environments", "deploy", {"status": "success"})
    shipped.reply("git.fake", "open-change", {"status": "error", "cause": "No commits between main and back-merge/v1.3.0"})
    shipped.tell("resume", code=3)
    file = shipped.root / ".ah/config.yaml"
    file.write_text(file.read_text(encoding="utf-8").replace('"main": "stable"', '"main": "main"'), encoding="utf-8")
    shipped.tell("resume")
    assert shipped.went("git.create-tag", "git.merge") == ["git.merge", "git.create-tag"]
    assert shipped.data("release/release.finished")
