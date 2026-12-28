"""environments.describe, environments.deploy and environments.get-deploy."""

import json

import pytest

BRANCH, SHA, OTHER = "feature/7_Notes", "a" * 40, "b" * 40
SLUG = "feature-7-notes"
RUN = 'echo "$AH_MODE|$AH_VERSION|$AH_REF|$AH_SHA|$AH_SLUG" >> .fake/deploys && echo "$AH_SHA" > ".fake/$AH_SLUG"'
URL, REVISION = "https://${Slug}.example.com", "cat .fake/${Slug}"
CHANGE = {"name": "demo", "mode": "change", "ref": BRANCH, "sha": SHA}
RUNNING = {"name": "demo", "ref": BRANCH, "sha": SHA, "job": "5"}


def deploys(stand):
    file = stand.root / ".fake" / "deploys"
    return file.read_text(encoding="utf-8").splitlines() if file.exists() else []


def job(stand, state):
    stand.reply("cicd.fake", "get-job", {"status": "success", "data": {"state": state, "url": "https://ci/5"}})


def test_describe_gives_the_settings_of_an_environment(stand):
    stand.stand(url=URL, deploy={"job": "deploy"}, protection="staging")
    assert stand.done("describe", name="demo", mode="change", ref=BRANCH) == {
        "name": "demo", "use": "environments.fake", "server": "ssh-demo", "modes": ["change", "release"],
        "deploy": {"job": "deploy"}, "protection": "staging", "url": f"https://{SLUG}.example.com"}


def test_slug_fits_a_domain_name(stand):
    stand.stand(url="${Slug}")
    slug = stand.done("describe", name="demo", ref=f"fix/{'x' * 58}/tail")["url"]
    assert slug == f"fix-{'x' * 58}"


@pytest.mark.parametrize("settings", [{"modes": ["release"], "deploy": {"run": RUN}}, {}])
def test_mode_or_deploy_that_is_not_set_is_a_failure(stand, settings):
    stand.stand(**settings)
    assert stand.done("describe", name="demo")["name"] == "demo"
    assert stand.call("describe", name="demo", mode="change").code == 1
    assert stand.call("deploy", **CHANGE).code == 1
    assert not deploys(stand)


def test_command_deploys_again_even_if_the_commit_stands(stand):
    stand.stand(url=URL, deploy={"run": RUN}, revision=REVISION)
    assert stand.done("deploy", **CHANGE) == {"url": f"https://{SLUG}.example.com"}
    assert stand.done("deploy", **CHANGE) == {"url": f"https://{SLUG}.example.com"}   # прошлый деплой мог упасть после смены коммита
    assert deploys(stand) == [f"change||{BRANCH}|{SHA}|{SLUG}"] * 2


def test_command_that_fails_is_a_failure(stand):
    stand.stand(deploy={"run": "exit 5"})
    assert stand.call("deploy", **CHANGE).code == 1


def test_commit_is_the_one_of_the_ref_at_origin(stand):
    origin = stand.root.parent / "origin.git"
    stand.git("init", "-q", "--bare", str(origin))
    stand.git("remote", "add", "origin", str(origin))
    stand.git("tag", "-a", "v1.2.0", "-m", "v1.2.0")
    stand.git("push", "-q", "origin", "main", "v1.2.0")
    pushed = stand.git("rev-parse", "HEAD").strip()
    stand.commit("not pushed")
    stand.git("tag", "-f", "v1.2.0")
    stand.stand(deploy={"run": RUN})
    for ref in ("main", "v1.2.0"):
        stand.done("deploy", name="demo", mode="release", ref=ref, version="1.2.0")
    assert deploys(stand) == [f"release|1.2.0|main|{pushed}|main", f"release|1.2.0|v1.2.0|{pushed}|v1-2-0"]
    assert stand.call("deploy", name="demo", mode="release", ref="absent").refused(3)


def test_job_is_started_and_not_awaited(stand):
    stand.stand(deploy={"job": "deploy"}, protection="staging")
    stand.reply("cicd.fake", "run-job", {"status": "success", "data": {"id": "5", "url": "https://ci/5"}})
    assert stand.done("deploy", **CHANGE) == {"job": "5", "url": ""}
    [request] = stand.requests("cicd.fake", "run-job")
    assert request["input"] == {"job": "deploy", "ref": BRANCH, "protection": "staging",
                                "inputs": {"mode": "change", "version": "", "sha": SHA, "slug": SLUG}}


def test_deploy_is_over_when_the_job_and_the_revision_say_so(stand):
    stand.stand(revision=REVISION)
    stand.write(f".fake/{SLUG}", OTHER)
    job(stand, "pending")
    assert stand.done("get-deploy", **RUNNING) == {"state": "pending"}
    job(stand, "success")
    assert stand.done("get-deploy", **RUNNING) == {"state": "pending"}
    stand.write(f".fake/{SLUG}", SHA)
    assert stand.done("get-deploy", **RUNNING) == {"state": "success"}


def test_without_a_job_and_a_revision_the_deploy_is_over(stand):
    assert stand.done("get-deploy", name="demo", ref=BRANCH, sha=SHA) == {"state": "success"}


def test_failed_job_is_a_failure_with_its_address(stand):
    job(stand, "failure")
    result = stand.call("get-deploy", **RUNNING)
    [finding] = json.loads(result.out)["findings"]
    assert result.code == 1 and "https://ci/5" in finding["message"]["text"]


def test_wait_lasts_until_the_revision_changes_or_the_time_is_over(stand):
    stand.stand(revision=f"cat .fake/{SLUG}; echo {SHA} > .fake/{SLUG}")
    stand.write(f".fake/{SLUG}", OTHER)
    assert stand.done("get-deploy", name="demo", ref=BRANCH, sha=SHA, wait=30) == {"state": "success"}
    assert stand.call("get-deploy", name="demo", ref=BRANCH, sha=OTHER, wait=1).refused(3)


def test_revision_that_fails_is_told_before_the_time_is_over(stand):
    stand.stand(revision="echo no route; exit 7")
    first, last = stand.call("get-deploy", name="demo", ref=BRANCH, sha=SHA, wait=1).err.splitlines()
    assert "no route" in first and "no route" in last
