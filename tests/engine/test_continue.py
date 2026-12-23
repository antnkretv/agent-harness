"""Which run ah workflow run and the commands inside a run take."""

import pytest

from tests.engine.conftest import ASK, agent, begun, echo, said

BRANCH = '${{ .data.issue != null ? "task-" + .data.issue : "task-text" }}'
SWITCH = 'git switch -q -c "$NAME"'
TREE = 'git worktree add -q -b "$NAME" "../$NAME"'


def tasks(project, name="t-task", command=SWITCH):
    """Workflow that waits for a human on the branch it is started on, makes a branch of the task and gives the agent its step."""
    text = {"type": "string", "default": ""}
    project.workflow(name, {
        "ask": ASK,
        "start": {"inputs": {"worktree": {"type": "boolean", "default": False}},
                  "reads": {"issue": "optional"}, "writes": {"branch": BRANCH},
                  "steps": [{"id": "make", "uses": "shell", "with": {"run": command, "env": {"NAME": BRANCH}}}]},
        "work": [agent(f"{name}.work/work")],
        "look": {"inputs": {"note": text}, "reads": {"link": "optional"}, "steps": echo(f"look-${{{{ .inputs.note }}}}-{said('link')}")},
    }, [{"id": "ask", "with": {"subject": "The task"}}, {"id": "start", "with": {"worktree": "${{ .inputs.worktree }}"}},
        {"id": "work"}, {"id": "look", "with": {"note": "${{ .inputs.note }}"}}],
        inputs={"issue": {**text, "task": True, "expects": {"": {"text": ".+"}}}, "text": text, "note": text, "link": text,
                "worktree": {"type": "boolean", "default": False}},
        data={"task": {"type": "string", "kind": "task", "input": "text"}, "issue": {"type": "string", "input": "issue"},
              "link": {"type": "string", "input": "link"},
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
    assert run(tasked).refused(2)   # на main запуска нет, а новому нужна задача
    assert tasked.ah("workflow", "next").refused(2)
    assert tasked.ah("workflow", "cancel", "--id", first).code == 0


# В клоне может идти другая работа, поэтому ветку в нем не переключают.
def test_branch_that_stands_nowhere_gets_a_working_copy_of_its_own(tasked):
    first = working(tasked, "--issue", "A")
    tasked.git("switch", "-q", "main")
    result = run(tasked, "--issue", "A")
    assert begun(result) == first
    assert len(result.err.splitlines()) == 1
    assert "branch refs/heads/task-A" in tasked.git("worktree", "list", "--porcelain")
    assert tasked.git("branch", "--show-current").strip() == "main"


def test_branch_of_an_unfinished_run_takes_another_run(tasked):
    first = working(tasked, "--issue", "A")
    result = run(tasked, "--issue", "B")
    assert begun(result) != first
    [advice] = result.err.splitlines()
    assert first in advice and "--worktree" in advice
    assert begun(tasked.ah("workflow", "run", "t-flow")) != first
    assert not tasked.events("engine/run.cancelled")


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


def changes(project):
    """Flags that every continued run changed."""
    return [data.get("inputs") for data in project.data("engine/run.resumed")]


def test_run_that_goes_on_takes_a_new_value_of_a_flag(tasked):
    first = working(tasked, "--issue", "A", "--note", "one")
    assert begun(run(tasked, "--issue", "A", "--note", "one")) == first
    result = run(tasked, "--issue", "A", "--note", "two", "--link", "seen")
    assert begun(result) == first and not result.err
    assert changes(tasked)[-2:] == [None, {
        "note": {"value": "two", "was": "one", "source": "shell"}, "link": {"value": "seen", "was": "", "source": "shell"}}]
    assert begun(run(tasked)) == first   # не названный флаг остается прежним
    assert tasked.report(tasked.attempt()).code == 0
    assert (tasked.root / "seen.txt").read_text(encoding="utf-8").split() == ["look-two-seen"]
    assert [event["step"] for event in tasked.events("engine/step.started")].count("make") == 1


def test_new_value_that_comes_too_late_is_named(tasked):
    first = working(tasked, "--issue", "A")
    result = run(tasked, "--issue", "A", "--worktree")
    assert begun(result) == first
    [late] = result.err.splitlines()
    assert "--worktree" in late and "start" in late
    assert changes(tasked)[-1] == {"worktree": {"value": True, "was": False, "source": "shell"}}


def test_wrong_value_changes_nothing(tasked):
    working(tasked, "--issue", "A")
    before = tasked.events()
    for args in (("--worktree", "maybe"), ("--no-such-input", "1"), ("--skip", "work")):
        assert run(tasked, "--issue", "A", *args).refused(2)
    assert tasked.events() == before


def test_new_limit_counts_the_visits_that_were(accepting):
    first = begun(accepting.ah("workflow", "run", "t-accept", "--replies", "1"))
    assert begun(accepting.ah("workflow", "run", "t-accept", "--replies", "2")) == first
    assert accepting.ah("workflow", "accept", "--changes", "rename").code == 0
    assert not accepting.events("engine/run.blocked")
    assert accepting.ah("workflow", "accept", "--changes", "again").code != 0
    assert accepting.data("engine/run.blocked")[-1]["cause"] == "maxIterations"


def test_place_that_waits_may_be_skipped_by_a_new_flag(accepting):
    first = begun(accepting.ah("workflow", "run", "t-accept"))
    assert begun(accepting.ah("workflow", "run", "t-accept", "--skip", "ask")) == first
    assert changes(accepting)[-1] == {"skip": {"value": ["draft-ask"], "was": [], "source": "shell"}}
    assert accepting.data("engine/stage.skipped")[-1]["by"] == "flag"
    assert accepting.events("engine/run.finished")
