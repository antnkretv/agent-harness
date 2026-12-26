"""Check cicd/secrets: CI has the secrets of enabled extensions."""

import pytest

ROW = {"review": {"on": "label", "label": "run-review", "workflow": "issue-dev", "stage": "review"}}


def told(project):
    """Exit code of ah doctor and its line of the check."""
    result = project.ah("doctor", env={"AH_FAKE_TOKEN": "t0ken"})
    return result.code, [line for line in result.lines() if line.startswith("cicd/secrets")]


@pytest.fixture
def clean(ci):
    """Project with a row, whose doctor has nothing else to say."""
    ci.configure(ROW)
    ci.reply("cicd.fake", "get-secrets", {"status": "success", "data": {"names": ["AH_FAKE_TOKEN"]}})
    code, lines = told(ci)
    assert not lines, lines
    return ci


# Нужен ли необязательный секрет проекту, комплект не знает.
@pytest.mark.parametrize("required", [True, False])
def test_secret_that_ci_lacks_is_named(clean, required):
    clean.manifest("git.fake", settings={"token": {"required": required}})
    before, _ = told(clean)
    clean.reply("cicd.fake", "get-secrets", {"status": "success", "data": {"names": []}})
    code, [line] = told(clean)
    assert "AH_FAKE_TOKEN" in line
    assert code == (1 if required else before)


def test_one_of_the_secrets_that_replace_each_other_is_enough(clean):
    clean.manifest("git.fake", settings={"other": {"type": "string", "secret": True, "env": "AH_FAKE_OTHER"}})
    assert not told(clean)[1]
    clean.reply("cicd.fake", "get-secrets", {"status": "success", "data": {"names": []}})
    [line] = told(clean)[1]
    assert "AH_FAKE_TOKEN or AH_FAKE_OTHER" in line


def test_unknown_secrets_of_ci_are_a_finding(clean):
    clean.reply("cicd.fake", "get-secrets", {"status": "error", "cause": "no permission"})
    code, [line] = told(clean)
    assert code == 1 and "no permission" in line


# Без triggers запусков с секретами в CI нет.
def test_secrets_are_not_asked_without_rows(ci):
    assert not told(ci)[1]
    assert not ci.asked("cicd.fake", "get-secrets")
