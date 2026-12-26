"""ah cicd check: gates with the label ci over the diff of a PR."""

import json

FAILS = {"run": "exit 1", "format": "exit-code", "on": ["ci"]}


def test_pr_without_the_label_is_skipped(ci):
    ci.configure(checks={"project/lint": FAILS})
    ci.job(labels=["bug"])
    assert ci.ci("check").code == 0
    assert not ci.asked("cicd.fake", "annotate")


def test_label_of_the_kit_is_a_setting_of_git(ci):
    ci.configure(git={"label": "kit"}, checks={"project/lint": FAILS})
    ci.job(labels=["kit"])
    assert ci.ci("check").code == 1


def test_only_gates_of_ci_decide_and_their_findings_are_annotated(ci):
    ci.configure(checks={"project/lint": FAILS, "project/local": {**FAILS, "on": ["verify"]}})
    result = ci.ci("check")
    assert result.code == 1
    assert "project/lint" in result.out and "project/local" not in result.out
    [annotated] = ci.asked("cicd.fake", "annotate")
    assert [finding["ruleId"] for finding in annotated["findings"]] == ["project/lint"]


def test_advice_is_annotated_and_does_not_fail_the_job(ci):
    ci.write("advice.sarif", json.dumps({"runs": [{"results": [{"ruleId": "hint", "level": "note", "message": {"text": "Shorter"}}]}]}))
    ci.configure(checks={"project/lint": {"run": "cat advice.sarif", "format": "sarif", "on": ["ci"]}})
    result = ci.ci("check")
    assert result.code == 0 and "Shorter" in result.out
    [annotated] = ci.asked("cicd.fake", "annotate")
    assert [finding["ruleId"] for finding in annotated["findings"]] == ["hint"]


# PR идет в ветку выпуска, а не в базу из конфига.
def test_diff_is_taken_from_the_base_of_the_pr(ci):
    ci.configure(checks={"project/docs": {**FAILS, "paths": ["docs/**"]}})
    ci.git("switch", "-qc", "release/1.0.0")
    ci.write("docs/notes.md", "notes\n")
    ci.commit("docs")
    ci.git("switch", "-qc", "feature/x")
    ci.write("code.py", "")
    ci.commit("code")
    ci.job(base="release/1.0.0")
    assert ci.ci("check").code == 0


# Находки другого гейта при этом не теряются.
def test_gate_that_did_not_start_is_not_a_pass(ci):
    ci.configure(checks={"project/lint": FAILS, "project/none": {**FAILS, "run": "no-such-tool"}})
    result = ci.ci("check")
    assert result.refused(3)
    assert "project/none" in result.err and "project/lint" in result.err
    [annotated] = ci.asked("cicd.fake", "annotate")
    assert [finding["ruleId"] for finding in annotated["findings"]] == ["project/lint"]


def test_annotation_does_not_change_the_result(ci):
    ci.configure(checks={"project/lint": {**FAILS, "run": "true"}})
    ci.reply("cicd.fake", "annotate", {"status": "error", "cause": "no permission"})
    result = ci.ci("check")
    assert result.code == 0
    assert "no permission" in result.out


# Без гейтов с меткой ci ставить зависимости незачем.
def test_apps_are_prepared_for_the_gates_of_ci(ci):
    stack = [{"path": str(ci.fake("stack.fake")), "dir": "."}]
    ci.configure(stack=stack, checks={"project/lint": {**FAILS, "on": ["verify"]}})
    assert ci.ci("check").code == 0
    assert not ci.asked("stack.fake", "prepare")
    ci.configure(stack=stack, checks={"project/lint": {**FAILS, "run": "true"}})
    assert ci.ci("check").code == 0
    assert ci.asked("stack.fake", "prepare") == [{"app": {"dir": ".", "use": "fake"}, "ci": True}]
