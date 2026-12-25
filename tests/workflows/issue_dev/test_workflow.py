"""Declaration of the issue-dev workflow: its stages, what only the project sets and the round limit."""

import json

import pytest

LIMIT = "${{ .inputs.rounds }}"
REPLIES = "${{ .inputs.replies }}"


@pytest.mark.parametrize("section", [
    {"inputs": {"rounds": "1"}},
    {"stages": {"review": {"enabled": False}}},
    {"inputs": {"review": "ci"}},
    {"inputs": {"checks": "none"}},
    {"inputs": {"merge": "agent"}},
    {"settings": {"tests": {"e2e": {"run": "true", "format": "exit-code"}}}},
], ids=json.dumps)
def test_personal_layer_may_not_weaken_the_workflow(project, section):
    project.local_config({"workflows": {"issue-dev": section}})
    assert "core/layers" in project.ah("doctor").findings()
    assert project.ah("gate").refused(2)


def test_personal_layer_may_choose_what_does_not_weaken_the_checks(project):
    project.local_config({"workflows": {"issue-dev": {"inputs": {"worktree": True}}}})
    assert "core/layers" not in project.ah("doctor").findings()


def test_files_refer_to_what_exists(workflow):
    assert not workflow.findings
    assert not workflow.unread()
    assert not workflow.unwritten()
    assert not workflow.last()
    assert not workflow.unnamed("task", "plan", "feedback", "findings", "verdicts", "advice", "conflicts")


def test_inputs_that_name_the_task(workflow):
    assert workflow.names() == {"issue"}


def test_stages_in_the_order_of_the_work(workflow):
    assert list(workflow.places) == ["start", "plan", "plan-accept", "implement", "change-accept", "wrap-up",
                                     "review", "fix", "verify", "ready", "finish"]


def test_run_may_skip_the_plan_the_review_and_both_acceptances(workflow):
    assert workflow.optional() == {"plan", "plan-accept", "change-accept", "review"}


def test_round_limit_covers_both_places_of_the_loop(workflow):
    review, fix = workflow.places["review"], workflow.places["fix"]
    assert (review["maxIterations"], fix["maxIterations"]) == (LIMIT, LIMIT)
    assert (review["onFailure"], review["next"], fix["next"]) == ("fix", "verify", "review")
    assert workflow.writers("findings") == {"review"}
    assert workflow.readers("findings")["fix"] == "required"
    assert workflow.stages["fix"]["writes"] == {"findings": None}   # разобранное не доходит до ready, если ревью дальше пропустят


def test_verify_ready_and_finish_have_one_limit(workflow):
    assert len({workflow.places[name]["maxIterations"] for name in ("verify", "ready", "finish")}) == 1


@pytest.mark.parametrize("work, acceptance", [("plan", "plan-accept"), ("implement", "change-accept")])
def test_findings_of_a_human_return_to_the_work_they_are_about(workflow, work, acceptance):
    asked, done = workflow.places[acceptance], workflow.places[work]
    assert (asked["stage"], asked["onFailure"]) == ("accept", work)
    # После согласия и после разбора значения нет, поэтому замечания не приходят дважды и не доходят до чужой работы.
    assert workflow.stages["accept"]["writes"] == {"feedback": "${{ .steps.reply.output.text }}"}
    stage = workflow.stages[work]
    assert (stage["reads"]["feedback"], stage["writes"]["feedback"]) == ("optional", None)
    assert (asked["maxIterations"], done["maxIterations"]) == (REPLIES, REPLIES)
    assert ".run.attended" in asked["if"]


def test_run_goes_to_a_ready_change_without_a_stop_unless_an_acceptance_is_asked_for(workflow):
    accept = workflow.data["inputs"]["accept"]
    assert (accept["default"], accept["enum"]) == ("none", ["none", "change", "all"])
    assert workflow.places["plan-accept"]["if"] == '${{ .run.attended && .inputs.accept == "all" && .data.plan != null }}'
    assert workflow.places["change-accept"]["if"] == '${{ .run.attended && .inputs.accept != "none" }}'


def test_human_accepts_or_corrects_by_a_choice(workflow):
    given = steps(workflow, "accept")["reply"]["with"]
    assert (given["accept"], given["revise"]) == ("Принять как есть", "Внести корректировки")


@pytest.mark.parametrize("stage", ["plan", "implement"])
def test_process_of_a_methodology_gets_the_same_findings_as_the_agent(workflow, stage):
    [wrapped] = [step for step in workflow.stages[stage]["steps"] if "procedure" in step.get("with", {})]
    assert wrapped["with"]["procedure"] == {"from": "${{ .inputs.planner }}", "name": stage}
    assert wrapped["with"]["feedback"] == "${{ .data.feedback }}"
    assert workflow.places[stage]["with"]["planner"] == "${{ .inputs.plan }}"
    assert not {"reviewers", "capability", "parallel"} & wrapped["with"].keys()


def steps(workflow, stage):
    return {step["id"]: step for step in workflow.stages[stage]["steps"]}


def test_text_of_the_plan_reaches_every_step_that_writes_the_code(workflow):
    assert (workflow.writers("plan"), workflow.readers("plan")) == ({"plan"}, {"implement": "optional"})
    work = steps(workflow, "implement")
    assert {work[name]["with"]["plan"] for name in ("implement", "revise", "procedure")} == {"${{ .data.plan }}"}


def test_plan_of_the_task_as_it_was_is_dropped(workflow):
    assert workflow.stages["start"]["writes"]["plan"] is None


# Шаги прошлого захода выражение не видит, поэтому нужное после замечаний человека несут данные.
def test_visit_with_findings_of_a_human_keeps_what_the_first_one_made(workflow):
    writes = workflow.stages["implement"]["writes"]
    assert writes == {
        "message": "${{ .data.feedback == null ? .steps.simplify.output.message : .data.message }}",
        "squash": "${{ .data.feedback == null ? .steps.simplify.output.squash : .data.squash }}",
        "built": "${{ .data.feedback == null ? .steps.head.output.head : .data.built }}",
        "since": "${{ .data.feedback == null ? null : .data.built }}",
        "feedback": None}
    work = steps(workflow, "implement")
    assert {work[name]["if"] for name in ("simplify", "head")} == {"${{ .data.feedback == null }}"}


def test_task_text_has_one_source_and_the_same_form_wherever_it_is_read(workflow):
    assert [name for name, spec in workflow.data["data"].items() if spec.get("kind") == "task"] == ["task"]
    assert workflow.writers("task") == {"start"}
    assert workflow.readers("task") == {
        "start": "optional", "plan": "required", "implement": "required", "review": "optional", "verify": "required"}
    text = '.steps.issue.output.title + "\\n\\n" + .steps.issue.output.body'
    assert text in workflow.stages["start"]["writes"]["task"]
    assert text in workflow.stages["verify"]["writes"]["task-edit"]
    assert text in steps(workflow, "review")["round"]["with"]["task"]
    assert text in steps(workflow, "verify")["same-task"]["switch"][0]["if"]


def test_task_edited_during_the_run_returns_it_to_the_start(workflow):
    first = [step["id"] for step in workflow.stages["verify"]["steps"]][:2]
    assert first == ["issue", "same-task"]
    assert steps(workflow, "verify")["same-task"]["switch"][0]["next"] == "fail"
    # Другое падение этапа запуск не возвращает, а счет заходов сбрасывает только правка человека.
    assert workflow.places["verify"]["onFailure"] == [
        {"if": '${{ .data.task-edit == "human" }}', "next": "start", "resetIterations": True},
        {"if": '${{ .data.task-edit == "kit" }}', "next": "start"}]


def test_requirements_are_collected_on_every_visit_without_a_plan(workflow):
    assert steps(workflow, "implement")["requirements"]["if"] == "${{ .data.plan == null && .data.feedback == null }}"


def test_review_on_its_own_finds_the_issue_and_reads_it(workflow):
    review = steps(workflow, "review")
    assert review["issue"]["uses"] == "tracker.get-issue"
    assert ".data.task == null" in review["issue"]["if"] and ".steps.prepare.output.issue" in review["issue"]["with"]["key"]
    assert not [name for name, spec in workflow.stages["review"]["inputs"].items() if "default" not in spec]
    assert set(workflow.stages["review"]["reads"].values()) == {"optional"}


# Срок CI вышел - переход назад: с --review local выбор тот же, и начатый круг не повторяется.
def test_place_of_the_round_is_chosen_by_one_step(workflow):
    review = steps(workflow, "review")
    assert [name for name, step in review.items() if ".inputs.review" in json.dumps(step)] == ["where"]
    assert [way["next"] for way in review["where"]["switch"]] == ["open", "last-review", "clear-request", "round"]
    assert ".steps.wait-ci == null" in review["where"]["switch"][2]["if"]
    assert review["wait-ci"]["onFailure"] == "where"


def test_review_looks_at_the_change_from_the_base_of_its_own(workflow):
    assert steps(workflow, "review")["round"]["with"]["base"] == \
        "${{ .steps.prepare != null ? .steps.prepare.output.base : .data.base }}"


# PR видит вся команда: до конца работы его открывает только круг в CI.
def test_change_is_opened_when_all_is_done_or_the_round_in_ci_needs_it(workflow):
    assert {f"{stage}.{step['id']}" for stage, step in workflow.steps() if step.get("uses") == "git.open-change"} == {
        "review.open", "ready.open", "finish.link"}
    assert workflow.writers("change") == {"review", "ready"}
    assert workflow.stages["review"]["writes"]["change"] == "${{ .steps.prepare != null ? .steps.prepare.output.number : .data.change }}"
    review, ready = steps(workflow, "review"), steps(workflow, "ready")
    assert review["where"]["switch"][0] == {"if": '${{ .inputs.review == "ci" && .steps.prepare == null }}', "next": "open"}
    assert review["open"]["next"] == "prepare"   # у open нет условия: переход пропущенного шага не действует
    assert "if" not in review["open"]
    order = list(ready)
    assert order.index("ready") < order.index("push") < order.index("open") < order.index("mark-ready")


# CI чинят внутри этапа, а PR за это время могут влить: без номера открылся бы второй.
def test_repeated_ready_keeps_the_change_it_has_opened(workflow):
    ready, number = steps(workflow, "ready"), "${{ .steps.open != null ? .steps.open.output.number : .data.change }}"
    assert ready["open"]["with"]["number"] == ready["mark-ready"]["with"]["number"] == number
    assert workflow.stages["ready"]["writes"]["change"] == number


def test_review_on_its_own_looks_for_the_change_of_its_branch(workflow):
    prepare = steps(workflow, "review")["prepare"]
    assert ".data.message == null" in prepare["if"]
    assert prepare["with"]["branch"] == "${{ .steps.open == null && .data.change == null ? .data.branch : null }}"


def test_corrections_of_a_human_are_pushed_without_a_squash_too(workflow):
    assert steps(workflow, "wrap-up")["push"]["if"] == "${{ .inputs.push && .data.since != null && .steps.squash == null }}"


def test_verdict_of_a_local_round_leaves_the_session_nowhere(workflow):
    review, fix = steps(workflow, "review"), steps(workflow, "fix")
    assert all("!.run.attended && .steps.prepare != null" in review[name]["if"] for name in ("publish", "notify"))
    assert fix["reply"]["if"] == "${{ .data.change != null }}"
    assert fix["push"]["if"] == "${{ .data.change != null || .inputs.push }}"


# Апрув стоит до мержа: исправленная задача ведет назад через start, но мимо ревью.
def test_new_head_after_the_approval_needs_no_other_round(workflow):
    ready, finish = workflow.places["ready"], workflow.places["finish"]
    assert not {"next", "onFailure"} & ready.keys() and "next" not in finish
    assert "review" not in {way["next"] for way in finish["onFailure"]}
    assert (workflow.writers("verdicts"), workflow.readers("verdicts")) == ({"review"}, {"review": "optional"})
    assert workflow.stages["review"]["writes"]["approved"] == '${{ .steps.verdict.outcome == "success" }}'
    assert workflow.places["review"]["if"] == "${{ .data.approved == null || !.data.approved }}"
    assert steps(workflow, "review")["round"]["with"]["verdicts"] == "${{ .data.verdicts }}"
    assert workflow.writers("head") == {"ready"}
    assert steps(workflow, "finish")["merge-agent"]["with"]["headSha"] == "${{ .data.head }}"


def test_merge_is_chosen_by_the_step_itself(workflow):
    finish = steps(workflow, "finish")
    assert {name: finish[name]["if"] for name in ("merge-human", "merge-agent")} == {
        "merge-human": '${{ .inputs.merge == "human" }}', "merge-agent": '${{ .inputs.merge == "agent" }}'}


# Флаг не перекрывает ни один этап: он действует, пока задача не закрыта. Отложенное требование задачу не закрывает.
def test_link_to_the_issue_is_what_the_flag_and_the_human_say_until_the_end(workflow):
    assert (workflow.writers("link"), workflow.readers("link")) == (
        set(), {"review": "optional", "ready": "optional", "finish": "required"})
    link = '${{ len(.run.deferred) > 0 ? "Refs" : .data.link }}'
    finish = steps(workflow, "finish")
    opened = [steps(workflow, stage)["open"]["with"] for stage in ("review", "ready")]
    assert opened[0] == {name: value for name, value in opened[1].items() if name != "number"} and opened[0]["link"] == finish["link"]["with"]["link"] == link
    assert list(finish)[:2] == ["opened", "link"] and ".run.change != null" in finish["link"]["if"]
    assert (finish["opened"]["uses"], finish["opened"]["with"]) == ("git.get-change", {"number": "${{ .data.change }}"})
    assert finish["link"]["with"]["number"] == "${{ .data.change }}" and "number" not in opened[0]
    assert '.data.link == "Closes" && len(.run.deferred) == 0' in finish["after-merge"]["if"]


def test_change_closed_without_a_merge_ends_the_run(workflow):
    finish = steps(workflow, "finish")
    assert finish["merge-human"]["with"]["if"] == '${{ .last.output.state != "open" }}'
    state = '.steps.merge-human.outcome == "success" ? .steps.merge-human.output.state : .steps.opened.output.state'
    assert finish["change-closed"]["switch"] == [{"if": f'${{{{ ({state}) == "closed" }}}}', "next": "fail"}]
    assert [name for name in finish if name in ("merge-human", "change-closed", "merge-agent")] == ["merge-human", "change-closed", "merge-agent"]


# Шаг мержа отключил проект или пропустил человек: прочитанное в начале этапа устарело, PR спрашивают заново.
def test_issue_and_branch_stay_until_the_change_is_merged(workflow):
    finish = steps(workflow, "finish")
    assert (finish["current"]["uses"], finish["current"]["with"]) == ("git.get-change", {"number": "${{ .data.change }}"})
    assert finish["current"]["if"] == '${{ .steps.merge-human.outcome != "success" && .steps.merge-agent.outcome != "success" }}'
    assert finish["not-merged"]["switch"] == [
        {"if": '${{ .steps.current != null && .steps.current.output.state != "merged" }}', "next": "end"}]
    order = list(finish)
    assert order.index("merge-agent") < order.index("current") < order.index("not-merged") < order.index("after-merge") < order.index("cleanup")


def test_agent_that_could_not_merge_goes_on_without_a_human(workflow):
    assert workflow.places["finish"]["onFailure"] == [
        {"if": '${{ .inputs.merge == "agent" && .run.change != null }}', "next": "ready"}]
    finish = steps(workflow, "finish")
    assert (finish["merge-agent"]["onFailure"], finish["sync-base"]["next"]) == ("sync-base", "fail")
    assert (workflow.writers("conflicts"), workflow.readers("conflicts")) == ({"finish"}, {"ready": "optional"})
    assert steps(workflow, "ready")["ready"]["with"]["conflicts"] == "${{ .data.conflicts }}"


def test_base_of_the_run_is_the_base_of_its_change(workflow):
    assert workflow.data["data"]["base"]["kind"] == "base"
    assert {steps(workflow, stage)[name]["with"]["base"] for stage, name in (
        ("implement", "sync-base"), ("wrap-up", "squash"), ("review", "open"), ("ready", "open"), ("finish", "sync-base"))} == {"${{ .data.base }}"}


def test_advice_of_the_review_reaches_the_step_that_makes_the_change_ready(workflow):
    assert workflow.readers("findings")["ready"] == "optional"
    assert steps(workflow, "ready")["ready"]["with"]["advice"] == "${{ .data.findings }}"


def test_steps_of_the_tracker_need_both_the_tracker_and_the_issue(workflow):
    used = {f"{stage}.{step['id']}": step.get("if", "") for stage, step in workflow.steps() if step.get("uses", "").startswith("tracker.")}
    assert set(used) == {"start.issue", "review.issue", "review.link-issue", "verify.issue", "ready.link-issue", "finish.after-merge"}
    assert all(".settings.tracker != null" in condition and "issue != null" in condition for condition in used.values())


def test_final_gates_run_in_the_session_only_when_asked_for(workflow):
    assert steps(workflow, "ready")["ready"]["acceptance"][0] == {"gate": "checks", "if": '${{ .inputs.checks == "local" }}'}


def test_run_without_final_gates_does_not_wait_for_the_job_of_the_project(workflow):
    assert steps(workflow, "ready")["ci"]["if"] == '${{ .settings.cicd != null && .inputs.checks != "none" }}'


# В with шага агента новое значение повторило бы его работу.
def test_value_is_read_by_the_step_that_needs_it(workflow):
    assert [name for name, step in steps(workflow, "implement").items() if ".inputs.push" in json.dumps(step)] == ["push"]
    assert ".inputs.checks" not in json.dumps(steps(workflow, "ready")["ready"]["with"])


def test_run_of_a_child_takes_flags_of_its_own(project):
    result = project.ah("workflow", "run", "issue-dev", "--issue", "2", "--base", "feat/1", "--merge", "agent", "--skip", "accept", "--worktree")
    assert result.refused(3), result.err
    result = project.ah("workflow", "run", "issue-dev", "--issue", "2", "--base", "--worktree")
    assert result.refused(2) and "--base" in result.err


def test_run_without_a_task_is_refused_before_the_first_step(project):
    result = project.ah("workflow", "run", "issue-dev")
    assert result.refused(2)
    assert "--text" in result.err
    assert project.ah("workflow", "run", "issue-dev", "--text", "Add a file").refused(3)


def test_places_pass_only_parameters_of_the_run_and_the_subject_of_an_acceptance(workflow):
    assert workflow.carried() == {
        "plan-accept.subject", "change-accept.subject", "wrap-up.accepted"}


# Код 3 - входы и данные приняты, отказывает уже исполнитель этапов.
@pytest.mark.parametrize("skip", ["plan", "accept", "review", "plan,accept,review"])
def test_every_required_value_has_a_source_without_the_optional_places(project, skip):
    result = project.ah("workflow", "run", "issue-dev", "--issue", "7", "--skip", skip)
    assert result.refused(3), result.err


def test_run_takes_flags_that_weaken_the_control_as_arguments(project):
    result = project.ah("workflow", "run", "issue-dev", "--issue", "7", "--merge", "agent", "--checks", "none", "--rounds", "max",
                        "--parallel", "max", "--skill", "port-ui", "--skip", "plan,accept,review")
    assert result.refused(3), result.err


@pytest.mark.parametrize("place, args, code, named", [
    ("review", (), 3, ""),
    ("review", ("--change", "7", "--issue", "PROJ-1"), 3, ""),
    ("plan", (), 2, "--task"),
    ("plan", ("--task", "Add a file"), 3, ""),
    ("implement", ("--task", "Add a file"), 2, "--branch"),
    ("implement", ("--task", "Add a file", "--branch", "task", "--base", "main"), 3, ""),
    ("fix", ("--change", "7", "--branch", "task", "--findings", "all"), 2, "--findings"),
    ("fix", ("--change", "7", "--branch", "task", "--findings", '[{"ruleId": "a/b", "message": {"text": "wrong"}}]'), 3, ""),
])
def test_place_on_its_own_names_the_data_it_lacks(project, place, args, code, named):
    result = project.ah("workflow", "run", "issue-dev", "--stage", place, *args)
    assert result.refused(code), result.err
    assert named in result.err


@pytest.mark.parametrize("name, code", [("plan", 3), ("scheme", 2)])
def test_stage_of_the_project_may_write_the_plan_instead_of_the_built_in_one(project, name, code):
    project.write(".ah/workflows/issue-dev/stages/own-plan/stage.yaml", json.dumps({
        "reads": {"task": "required", "feedback": "optional"},
        "writes": {name: "${{ .steps.plan.output.text }}", "feedback": None},
        "steps": [{"id": "plan", "uses": "shell", "with": {"run": "cat plan.md", "env": {"TASK": "${{ .data.task }}", "FEEDBACK": "${{ .data.feedback }}"}}}]}))
    project.config({"workflows": {"issue-dev": {
        "stages": {"plan": {"enabled": False}}, "before": {"plan-accept": [{"id": "own-plan"}]}}}})
    result = project.ah("workflow", "run", "issue-dev", "--issue", "7")
    assert result.refused(code), result.err
    assert ("writes.scheme" in result.err) == (name == "scheme")
