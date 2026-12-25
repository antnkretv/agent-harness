"""Runs of one project side by side: a run whose branch is the base of the runs started from it."""

import pytest

from engine.api import context
from tests.engine.conftest import ASK, agent, begun

BRANCH = '${{ "feat/" + .data.issue }}'
START = 'if [ "$TREE" = yes ]; then git worktree add -q -b "$NAME" "../$NAME" "$BASE"; else git switch -q -c "$NAME" "$BASE"; fi'
SAVE = 'echo done > "$ISSUE.txt" && git add "$ISSUE.txt" && git commit -q -m "$ISSUE"'
MERGE = 'git -C "$(git worktree list --porcelain | sed -n "1s/^worktree //p")" merge -q -m "$NAME" "$NAME"'
TEXT = {"type": "string", "default": ""}


def shell(name, run, **fields):
    env = {"ISSUE": "${{ .data.issue }}", "NAME": "${{ .data.branch }}"}
    return {"id": name, "uses": "shell", "with": {"run": run, "env": env}, **fields}


# Мерж в ветку, которая стоит в основном клоне, заменяет PR на хостинге.
@pytest.fixture
def tasked(flow):
    """Project with the branch develop and t-task: a branch from its base, work, an acceptance and a merge by a human or an agent."""
    who = {"type": "string", "default": "human", "enum": ["human", "agent"]}
    flow.workflow("t-task", {
        "start": {
            "inputs": {"base": TEXT, "worktree": {"type": "boolean", "default": False}}, "reads": {"issue": "required"},
            "writes": {"branch": BRANCH, "base": "${{ .inputs.base }}"},
            "steps": [{"id": "make", "uses": "shell", "with": {"run": START, "env": {
                "NAME": BRANCH, "BASE": "${{ .inputs.base }}", "TREE": '${{ .inputs.worktree ? "yes" : "no" }}'}}}]},
        "work": {"reads": {"issue": "required", "branch": "required"}, "steps": [agent("t-task.work/work"), shell("save", SAVE)]},
        "ask": ASK,
        "merge": {"inputs": {"merge": who}, "reads": {"issue": "required", "branch": "required"}, "steps": [
            {"id": "human", "if": '${{ .inputs.merge == "human" }}', "uses": "wait", "with": {"event": "engine/human.reply"}},
            shell("agent", MERGE, **{"if": '${{ .inputs.merge == "agent" }}'})]},
    }, [{"id": "start", "with": {"base": "${{ .inputs.base }}", "worktree": "${{ .inputs.worktree }}"}}, {"id": "work"},
        {"id": "ask", "optional": True, "onFailure": "work", "with": {"subject": "The change"}},
        {"id": "merge", "with": {"merge": "${{ .inputs.merge }}"}}],
        inputs={"issue": {"type": "string", "task": True}, "base": {"type": "string", "default": "main"},
                "worktree": {"type": "boolean", "default": False}, "merge": who},
        data={"issue": {"type": "string", "input": "issue"}, "branch": {"type": "string", "kind": "branch"},
              "base": {"type": "string", "kind": "base"}, "feedback": {"type": "string"}})
    flow.git("branch", "develop")
    return flow


def of(project, run, *types):
    """Journal events of one run."""
    return [event for event in project.events(*types) if event["run"] == run]


def child(project, issue, cwd):
    """Starts a run whose base is the branch of the parent."""
    return begun(project.machine.ah("workflow", "run", "t-task", "--issue", issue, "--base", "feat/1", "--merge", "agent",
                                    "--skip", "ask", "--worktree", cwd=cwd))


def work(project, run):
    """Reports the last agent step of a run."""
    assert project.report(of(project, run, "engine/agent.task.assigned")[-1]["data"]["attempt"]).code == 0


def test_children_merge_themselves_into_the_branch_of_a_parent_that_a_human_merges(tasked):
    parent = begun(tasked.ah("workflow", "run", "t-task", "--issue", "1", "--merge", "human", "--base", "develop"))
    before = of(tasked, parent)
    copy = tasked.root.parent / "copy"
    tasked.git("worktree", "add", "-q", "--detach", str(copy))
    children = [child(tasked, "2", tasked.root), child(tasked, "3", copy)]
    for run in children:
        [started] = [event["data"] for event in of(tasked, run, "engine/run.started")]
        assert {name: started["inputs"][name] for name in ("base", "merge")} == {"base": "feat/1", "merge": "agent"}
        assert {started["sources"][name] for name in ("base", "merge", "skip", "worktree")} == {"shell"}
    for run in children:
        work(tasked, run)
        assert of(tasked, run, "engine/run.finished")
        assert all("attempt" in event["data"] for event in of(tasked, run, "engine/step.waiting"))   # человека не ждал
    assert of(tasked, parent) == before
    assert all((tasked.root / f"{issue}.txt").exists() for issue in ("2", "3"))

    work(tasked, parent)
    for _ in range(2):   # приемка и мерж
        assert of(tasked, parent, "engine/step.waiting") and not of(tasked, parent, "engine/run.finished")
        assert tasked.ah("workflow", "accept").code == 0
    assert of(tasked, parent, "engine/run.finished")
    assert not [event for event in of(tasked, parent, "engine/run.resumed") if "inputs" in event["data"]]


def test_flags_of_a_run_do_not_pass_to_the_runs_started_from_it(tasked):
    begun(tasked.ah("workflow", "run", "t-task", "--issue", "1", "--merge", "agent", "--base", "develop", "--skip", "ask"))
    second = begun(tasked.ah("workflow", "run", "t-task", "--issue", "2", "--worktree"))
    [started] = [event["data"] for event in of(tasked, second, "engine/run.started")]
    assert (started["inputs"]["merge"], started["inputs"]["base"]) == ("human", "main")
    assert (started["sources"]["merge"], started.get("skip", [])) == ("config", [])


def test_agent_step_is_told_the_base_of_its_run(tasked, in_project):
    begun(tasked.ah("workflow", "run", "t-task", "--issue", "1", "--base", "develop"))
    assert context.current()["base"] == "develop"


def test_agent_step_may_name_a_base_of_its_own(tasked, in_project):
    tasked.workflow("t-base", {"main": [agent("t-base.main/work", base="develop")]})
    begun(tasked.ah("workflow", "run", "t-base"))
    assert context.current()["base"] == "develop"
