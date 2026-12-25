"""Which run ah workflow run and the commands inside a run take."""

import zipfile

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
                "worktree": {"type": "boolean", "default": False, "apart": True}},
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


def test_task_named_in_part_fits_every_run_with_these_values(flow):
    text = {"type": "string", "default": "", "task": True}
    flow.workflow("t-two", {"ask": ASK}, [{"id": "ask", "with": {"subject": "The alert"}}],
                  inputs={"place": text, "alert": text}, data={"feedback": {"type": "string"}})

    def two(*args):
        return flow.ah("workflow", "run", "t-two", *args)

    first = begun(two("--place", "prod", "--alert", "a"))
    assert begun(two("--place", "prod")) == first
    second = begun(two("--place", "prod", "--alert", "b"))
    result = two("--place", "prod")
    assert result.refused(2) and first in result.err and second in result.err
    assert begun(two("--alert", "b")) == second
    assert begun(two("--place", "test")) not in (first, second)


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
    assert not tasked.events("engine/stage.restarted")   # work этих значений не использует


def modes(flow, **place):
    """Workflow whose place asks one agent or another by its flag and then tells who worked."""
    mode = {"type": "string", "default": "own"}
    chosen = [{**agent(f"t-mode.main/{name}"), "if": f'${{{{ .inputs.mode == "{name}" }}}}'} for name in ("own", "other")]
    who = '${{ .steps.own != null ? "own" : "other" }}'
    flow.workflow("t-mode", {"main": {"inputs": {"mode": mode}, "steps": [*echo("begins"), *chosen, {
        "id": "tell", "uses": "shell", "with": {"run": "echo $WHO >> seen.txt", "env": {"WHO": who}}}]}},
        [{"id": "main", "maxIterations": 1, "with": {"mode": "${{ .inputs.mode }}"}, **place}],
        inputs={"mode": mode, "limit": mode})


# Шаг own стоит раньше: без возврата запуск к нему не пришел бы.
def test_run_returns_to_the_step_that_has_used_the_flag(flow):
    modes(flow)
    old = flow.start("t-mode", "--mode", "other")
    new = flow.start("t-mode", "--mode", "own")
    [restarted] = flow.events("engine/stage.restarted")
    assert (restarted["stage"], restarted["step"], restarted["data"]) == (
        "main", "other", {"to": "own", "changed": ["inputs.mode"], "attempt": old})
    assert flow.report(old).code != 0
    assert flow.report(new).code == 0
    assert (flow.root / "seen.txt").read_text(encoding="utf-8").split() == ["begins", "own"]
    assert [started["iteration"] for started in flow.data("engine/stage.started")] == [1]   # не новый заход
    assert flow.events("engine/run.finished")


@pytest.mark.parametrize("args", [(), ("--mode", "other"), ("--limit", "2")], ids=str)
def test_place_goes_on_when_nothing_it_reads_has_changed(flow, args):
    modes(flow)
    attempt = flow.start("t-mode", "--mode", "other")
    assert flow.start("t-mode", *args) == attempt
    assert not flow.events("engine/stage.restarted")


# Режим условие шага агента уже прошло с тем же итогом, push нужен только шагу после него.
@pytest.mark.parametrize("args, seen", [(("--push",), ["pushed", "own"]), (("--mode", "other"), ["other"])], ids=str)
def test_agent_goes_on_when_the_new_value_changes_nothing_that_was_done(flow, args, seen):
    inputs = {"mode": {"type": "string", "default": "own"}, "push": {"type": "boolean", "default": False}}
    [pushed] = echo("pushed")
    flow.workflow("t-late", {"main": {"inputs": inputs, "steps": [
        {**agent("t-late.main/work"), "if": '${{ .inputs.mode != "none" }}'},
        {**pushed, "id": "push", "if": "${{ .inputs.push }}"}, *echo("${{ .inputs.mode }}")]}},
        [{"id": "main", "with": {name: f"${{{{ .inputs.{name} }}}}" for name in inputs}}], inputs=inputs)
    attempt = flow.start("t-late")
    assert flow.start("t-late", *args) == attempt
    assert flow.report(attempt).code == 0
    assert not flow.events("engine/stage.restarted")
    assert (flow.root / "seen.txt").read_text(encoding="utf-8").split() == seen


def checked(flow):
    """Workflow whose agent step is accepted by checks in one mode, then waits for a check of the branch in all modes but none."""
    mode = {"type": "string", "default": "local"}
    work = {**agent("t-check.main/work"), "acceptance": [{"gate": "checks", "if": '${{ .inputs.mode == "local" }}'}]}
    wanted = '${{ .inputs.mode != "none" }}'
    flow.workflow("t-check", {"main": {"inputs": {"mode": mode}, "steps": [
        work, {"id": "check", "if": wanted, "uses": "shell", "with": {"run": "test -f done.txt"}, "onFailure": "work"},
        {"id": "reply", "if": wanted, "uses": "wait", "with": {"event": "engine/human.reply"}},
        *echo('${{ .steps.work.outcome + (.steps.check == null ? "-unchecked" : "-checked") }}')]}},
        [{"id": "main", "with": {"mode": "${{ .inputs.mode }}"}}], inputs={"mode": mode})


def begun_steps(flow):
    return [event["step"] for event in flow.events("engine/step.started")]


# Агент сдал работу дважды: первая не прошла проверку. Возврат идет к последнему разу, снятый гейт сданного отчета не отменяет.
@pytest.mark.parametrize("mode", ["local", "ci"])
def test_step_before_the_changed_one_keeps_its_last_result(flow, mode):
    checked(flow)
    assert flow.report(flow.start("t-check", "--mode", mode)).code == 0
    flow.done()
    assert flow.report(flow.attempt()).code == 0
    before = begun_steps(flow)
    assert flow.ah("workflow", "run", "t-check", "--mode", "none").code == 0
    assert flow.data("engine/stage.restarted") == [{"to": "check", "changed": ["inputs.mode"]}]
    assert begun_steps(flow) == [*before, "write"]
    assert (flow.root / "seen.txt").read_text(encoding="utf-8").split() == ["success-unchecked"]
    assert flow.events("engine/run.finished")


# Проверка упала и вернула запуск к агенту: ее прошлый результат с новым значением не сравнивают.
def test_second_try_of_a_step_goes_on_when_the_failed_check_is_switched_off(flow):
    checked(flow)
    assert flow.report(flow.start("t-check", "--mode", "ci")).code == 0
    attempt = flow.attempt()
    before = begun_steps(flow)
    assert before == ["work", "check", "work"]
    assert flow.start("t-check", "--mode", "none") == attempt
    assert flow.report(attempt).code == 0
    assert not flow.events("engine/stage.restarted")
    assert begun_steps(flow) == [*before, "write"]
    assert flow.events("engine/run.finished")


# Выбор после неудачи тот же, что с новым значением. Прошлая неудача видна в .steps и после перехода назад.
def test_step_that_has_taken_over_from_a_failed_one_goes_on(flow):
    place = {"type": "string", "default": "ci"}
    flow.workflow("t-where", {"main": {"inputs": {"place": place}, "steps": [
        {"id": "where", "switch": [{"if": '${{ .inputs.place == "ci" && .steps.remote == null }}', "next": "remote"}, {"next": "work"}]},
        {"id": "remote", "uses": "shell", "with": {"run": "false"}, "onFailure": "where", "next": "end"},
        agent("t-where.main/work")]}}, [{"id": "main", "with": {"place": "${{ .inputs.place }}"}}], inputs={"place": place})
    attempt = flow.start("t-where")
    assert flow.start("t-where", "--place", "local") == attempt
    assert not flow.events("engine/stage.restarted")


def test_gate_the_report_has_not_passed_returns_the_run_to_its_step(flow):
    checked(flow)
    flow.done()
    attempt = flow.start("t-check", "--mode", "ci")
    assert flow.start("t-check", "--mode", "local") == attempt   # отчета еще нет: гейт спросят с новым значением
    assert flow.start("t-check", "--mode", "ci") == attempt
    assert flow.report(attempt).code == 0
    assert flow.start("t-check", "--mode", "local") != attempt
    assert flow.data("engine/stage.restarted") == [{"to": "work", "changed": ["inputs.mode"]}]


def test_requirement_deferred_late_repeats_only_the_step_that_has_used_it(flow):
    flow.workflow("t-defer", {"plan": [agent("t-defer.plan/plan")], "close": [
        *echo('${{ len(.run.deferred) > 0 ? "Refs" : "Closes" }}'),
        {"id": "reply", "uses": "wait", "with": {"event": "engine/human.reply"}}]}, commit=False)
    flow.contract("t-defer.plan/plan", '  requirements: {type: "list[Requirement]", description: List}')
    flow.commit("defer")
    found = [{"id": number, "text": "Add a file", "quote": "add a file", "status": "open"} for number in (1, 2, 3)]
    assert flow.report(flow.start("t-defer"), data={"requirements": found}).code == 0
    for command, number, seen in (("drop", "3", ["Closes"]), ("defer", "1", ["Closes", "Refs"]), ("defer", "2", ["Closes", "Refs"])):
        assert flow.ah("workflow", "requirement", command, number, "--reason", "next PR").code == 0
        assert (flow.root / "seen.txt").read_text(encoding="utf-8").split() == seen
    [restarted] = flow.events("engine/stage.restarted")
    assert (restarted["stage"], restarted["step"], restarted["data"]) == (
        "close", "reply", {"to": "write", "changed": ["run.deferred"]})
    assert flow.ah("workflow", "accept").code == 0
    assert flow.events("engine/run.finished")


# Иначе отдельный finish закрыл бы задачу, которую отложенное требование оставляет открытой.
def test_run_of_one_stage_keeps_what_the_human_has_deferred(flow):
    word = {"word": {"type": "string"}}
    flow.workflow("t-later", {"plan": {"writes": {"word": '${{ "given" }}'}, "steps": [agent("t-later.plan/plan")]}, "close": {
        "reads": {"word": "required"}, "steps": echo("${{ .data.word }}-${{ len(.run.deferred) }}")}, "stop": [
        {"id": "reply", "uses": "wait", "with": {"event": "engine/human.reply"}}]}, data=word, commit=False)
    flow.contract("t-later.plan/plan", '  requirements: {type: "list[Requirement]", description: List}')
    flow.commit("later")
    found = [{"id": number, "text": "Add a file", "quote": "add a file", "status": "open"} for number in (1, 2)]
    assert flow.report(flow.start("t-later"), data={"requirements": found}).code == 0
    assert flow.ah("workflow", "requirement", "defer", "1", "--reason", "next PR").code == 0
    close = ("workflow", "run", "t-later", "--stage", "close")
    for _ in range(2):   # второй берет решение у первого
        assert flow.ah(*close).code == 0
    # Секрет объявили позже: в прошлом запуске он открыт, в новый попадает закрытым.
    secret = {"AH_FAKE_TOKEN": "add a file"}
    assert flow.ah(*close, env=secret).code == 0
    kept = zipfile.ZipFile(flow.root / flow.ah("workflow", "log", "export", env=secret).out.split()[-1])
    [requirements] = [kept.read(name).decode() for name in kept.namelist() if name.endswith("requirements/1.json")]
    assert "***" in requirements and "add a file" not in requirements
    assert flow.ah(*close, "--word", "flag").code == 0   # флаг данных прошлое не берет
    assert (flow.root / "seen.txt").read_text(encoding="utf-8").split()[-4:] == ["given-1"] * 3 + ["flag-0"]


def test_place_whose_condition_no_longer_holds_is_skipped(flow):
    modes(flow, **{"if": '${{ .inputs.limit != "none" }}'})
    flow.start("t-mode")
    assert flow.ah("workflow", "run", "t-mode", "--limit", "none").code == 0
    assert flow.data("engine/stage.skipped")[-1]["by"] == "condition"
    assert not flow.events("engine/stage.restarted")
    assert flow.events("engine/run.finished")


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


def test_value_that_ends_the_present_place_is_not_late(flow):
    flow.workflow("t-hold", {"main": [{"id": "hold", "uses": "wait", "with": {"event": "engine/human.reply"}}], "last": echo("done")},
                  [{"id": "main", "optional": True, "if": '${{ .inputs.ask == "yes" }}'}, {"id": "last"}],
                  inputs={"ask": {"type": "string", "default": "yes"}})
    assert flow.ah("workflow", "run", "t-hold").code == 0
    result = flow.ah("workflow", "run", "t-hold", "--ask", "no")
    assert (result.code, result.err) == (0, "")
    assert flow.events("engine/run.finished")
