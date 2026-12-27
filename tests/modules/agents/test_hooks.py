"""Hook rules of the agents module that hold the parameter parallel of a step."""

import pytest

from tests.engine.test_hooks import bound, hook


def edits(agents, path="notes.txt", **fields):
    """Tells whether an edit of a file is denied."""
    decision = agents.tell("tool.before", tool="edit", input={"path": str(path)}, **fields)
    return bool(decision) and decision["decision"] == "deny"


def starts(agents, name):
    """Tells whether the start of a subagent is denied."""
    decision = agents.tell("subagent.start", subagent=name)
    return bool(decision) and decision["decision"] == "deny"


def test_coordinator_edits_no_files_of_the_project(agents, tmp_path):
    agents.step(parallel="2")
    assert edits(agents) and edits(agents, agents.root / "notes.txt")
    assert not edits(agents, subagent="a")
    assert not edits(agents, tmp_path / "report.json")
    assert agents.tell("tool.before", tool="read", input={"path": "notes.txt"}) is None


# Копия задачи лежит в .ah/ основного клона, а сессия стоит в клоне.
def test_coordinator_edits_no_files_in_the_working_copy_of_the_task(agents):
    agents.step(parallel="2")
    task = agents.root / ".ah/worktrees/feature/7"
    agents.git("worktree", "add", "-q", "-b", "feature/7", str(task / "tree"))
    assert edits(agents, task / "tree/notes.txt")
    assert not edits(agents, task / "report.json") and not edits(agents, task / "tree/.ah/report.json")


def test_limit_counts_subagents_that_work(agents):
    agents.step(parallel="1")
    assert [starts(agents, name) for name in ("a", "b", "c")] == [False, True, True]
    agents.tell("subagent.stop", subagent="a")
    assert not starts(agents, "d")


@pytest.mark.parametrize("session", ["s1", "s2"])
def test_subagents_of_a_session_that_broke_off_take_no_place(agents, session):
    agents.step(parallel="1")
    assert not starts(agents, "lost")
    bound(agents, "t-step", session)
    assert hook(agents, {"event": "subagent.start", "subagent": "a"}, session) is None


# Координатор запускает пачку разом и отказов еще не видел.
def test_batch_over_the_limit_does_not_stop_the_run(agents):
    agents.step(parallel="1")
    assert [starts(agents, name) for name in ("a", "b", "c", "d")] == [False, True, True, True]
    agents.tell("tool.before", tool="read", input={"path": "notes.txt"})
    assert not agents.data("engine/run.blocked")


def test_session_works_alone_without_parallel_work(agents):
    agents.step(parallel="0")
    assert starts(agents, "a") and not edits(agents)


# Роль ведет субагент: без него шаг не исполнить.
def test_step_of_a_subagent_lets_it_start(agents):
    agents.step(parallel="0", mode="subagent")
    assert [starts(agents, name) for name in ("a", "b")] == [False, True]


def test_step_without_the_parameter_is_free(agents):
    agents.step()
    assert not starts(agents, "a") and not edits(agents)
