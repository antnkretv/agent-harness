"""Which run ah workflow run and the commands inside a run take."""

import pytest

from tests.engine.conftest import ASK, agent, begun, echo

BRANCH = '${{ .data.issue != null ? "task-" + .data.issue : "task-text" }}'
SWITCH = 'git switch -q -c "$NAME"'
TREE = 'git worktree add -q -b "$NAME" "../$NAME"'


def tasks(project, name="t-task", command=SWITCH):
    """Workflow that waits for a human on the branch it is started on, makes a branch of the task and gives the agent its step."""
    text = {"type": "string", "default": ""}
    project.workflow(name, {
        "ask": ASK,
        "start": {"reads": {"issue": "optional"}, "writes": {"branch": BRANCH},
                  "steps": [{"id": "make", "uses": "shell", "with": {"run": command, "env": {"NAME": BRANCH}}}]},
        "work": [agent(f"{name}.work/work")],
        "look": echo("look"),
    }, [{"id": "ask", "with": {"subject": "The task"}}, {"id": "start"}, {"id": "work"}, {"id": "look"}],
        inputs={"issue": {**text, "expects": {"": {"text": ".+"}}}, "text": text, "note": text},
        data={"task": {"type": "string", "kind": "task", "input": "text"}, "issue": {"type": "string", "input": "issue"},
              "branch": {"type": "string", "kind": "branch"}, "feedback": {"type": "string"}})


@pytest.fixture
def tasked(flow):
    """Project with t-flow and t-task."""
    tasks(flow)
    return flow


def run(project, *args):
    return project.ah("workflow", "run", "t-task", *args)


def working(project, *args):
    """Starts a run that has its own branch and returns its id."""
    found = begun(run(project, *args))
    assert project.ah("workflow", "accept").code == 0
    return found


def test_another_task_on_the_same_branch_starts_a_run_of_its_own(tasked):
    first, second = (begun(run(tasked, "--issue", key)) for key in ("A", "B"))
    third = begun(run(tasked, "--text", "Add a file"))
    assert len({first, second, third}) == 3
    assert begun(run(tasked, "--issue", "A")) == first
    assert begun(run(tasked, "--text", "Add a file")) == third
    assert {event["branch"] for event in tasked.events()} == {"main"}


def test_several_runs_of_a_branch_are_named_and_told_apart_by_their_id(tasked):
    first, second = (begun(run(tasked, "--issue", key)) for key in ("A", "B"))
    for command in (("run", "t-task"), ("next",), ("accept",), ("cancel",)):
        result = tasked.ah("workflow", *command)
        assert result.refused(2)
        assert all(name in result.err for name in (first, second, "A", "B", "main"))
    assert tasked.ah("workflow", "cancel", "--id", first).code == 0
    assert tasked.ah("workflow", "next").code == 0
    assert begun(run(tasked)) == second


def test_run_goes_on_in_its_own_branch(tasked):
    first = working(tasked, "--issue", "A")
    assert tasked.events()[-1]["branch"] == "task-A"
    assert begun(run(tasked)) == begun(run(tasked, "--issue", "A")) == first
    tasked.git("switch", "-q", "main")
    result = run(tasked, "--issue", "A")
    assert result.refused(2)
    assert "git switch task-A" in result.err
    assert run(tasked).refused(2)   # на main запуска нет, а новому нужна задача
    assert tasked.ah("workflow", "next").refused(2)
    assert tasked.ah("workflow", "cancel", "--id", first).code == 0


def test_branch_of_an_unfinished_run_takes_no_other_run(tasked):
    first = working(tasked, "--issue", "A")
    for args in (("t-task", "--issue", "B"), ("t-flow",)):
        result = tasked.ah("workflow", "run", *args)
        assert result.refused(2)
        assert f"ah workflow cancel --id {first}" in result.err
    tasked.git("switch", "-q", "main")
    assert begun(run(tasked, "--issue", "B")) != first
    tasked.git("switch", "-q", "task-A")
    assert tasked.ah("workflow", "cancel").code == 0
    assert begun(tasked.ah("workflow", "run", "t-flow")) != first


def test_run_of_one_stage_is_apart_from_the_whole_one(tasked):
    first = working(tasked, "--issue", "A")
    one = begun(run(tasked, "--stage", "work"))
    assert one != first
    assert begun(run(tasked, "--stage", "work")) == one
    assert begun(run(tasked)) == first
    assert begun(run(tasked, "--stage", "look")) not in (one, first)


def test_another_workflow_on_the_same_branch_has_its_own_run(tasked):
    first = begun(run(tasked, "--issue", "A"))
    other = begun(tasked.ah("workflow", "run", "t-flow"))
    assert other != first
    assert begun(tasked.ah("workflow", "run", "t-flow")) == other
    assert begun(run(tasked)) == first
    assert tasked.ah("workflow", "next").refused(2)


def test_run_with_a_worktree_leaves_the_main_clone_free(flow):
    tasks(flow, "t-task", TREE)
    first = working(flow, "--issue", "A")
    assert flow.events()[-1]["branch"] == "task-A"
    assert begun(run(flow, "--issue", "B")) != first
    assert begun(run(flow, "--issue", "A")) == first
    tree = flow.root.parent / "task-A"
    assert begun(flow.machine.ah("workflow", "run", "t-task", cwd=tree)) == first
    assert flow.machine.ah("workflow", "next", cwd=tree).code == 0


def test_run_that_goes_on_keeps_its_flags(tasked):
    first = begun(run(tasked, "--issue", "A", "--note", "one"))
    result = run(tasked, "--issue", "A", "--note", "two")
    assert result.refused(2)
    assert first in result.err and "--note" in result.err
    assert begun(run(tasked, "--issue", "A", "--note", "one")) == first
    assert begun(run(tasked, "--issue", "A")) == first
