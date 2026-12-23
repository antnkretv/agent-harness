"""ah workflow log show, export and prune, the id of a run, and the advice of ah doctor about the size of the journal."""

import json
import re
import shutil
import zipfile
from pathlib import Path

import pytest

from core.storage import open_storage
from tests.conftest import VERSION, write_extension
from tests.engine.conftest import agent, begun, echo, said

UNKNOWN = "3f2b8c1e-9d47-4a6b-8e21-5c7f0a9d1b34"
LONG = "x" * 200_000


def run(project, workflow: str, *args: str) -> str:
    """Starts or continues a run and returns its id."""
    return begun(project.ah("workflow", "run", workflow, *args))


def finished(project, count: int) -> list[str]:
    """Finishes runs with a long output and returns their ids in the order of their start."""
    project.shell_workflow("t-loud", f"python3 -c \"print('x' * {len(LONG)})\"")
    return [run(project, "t-loud") for _ in range(count)]


def shown(project, *args: str) -> list[str]:
    """Raw lines of ah workflow log show."""
    result = project.ah("workflow", "log", "show", *args)
    assert (result.code, result.err) == (0, "")
    return result.out.splitlines(keepends=True)


def ids(project, *args: str) -> list[str]:
    """Runs in the output of ah workflow log show, in order."""
    return list(dict.fromkeys(json.loads(line)["run"] for line in shown(project, *args)))


def exported(project, *args: str) -> Path:
    result = project.ah("workflow", "log", "export", *args)
    assert (result.code, result.err) == (0, "")
    [path] = result.lines()
    return project.root / path


def files(archive: Path) -> dict[str, str]:
    with zipfile.ZipFile(archive) as opened:
        return {name: opened.read(name).decode("utf-8") for name in opened.namelist()}


@pytest.mark.parametrize("args, named", [
    ("show --id x --take 1", "--id and --take"), ("export --take 1 --id x", "--id and --take"),
    ("show --take 0", "--take"), ("show --take two", "--take"), ("export --take -1", "--take"), ("export --take 1.5", "--take"),
    ("prune --skip -1", "--skip"), ("prune --skip 1.5", "--skip"), ("prune --skip all", "--skip"), ("show --json", "--json"),
])
def test_wrong_arguments_are_refused_before_anything_is_done(project, args, named):
    result = project.ah("workflow", "log", *args.split())
    assert result.refused(2)
    assert named.removeprefix("--") in result.err


def test_answer_of_run_starts_with_the_id_that_stays_in_every_session(flow):
    first = run(flow, "t-flow")
    assert {event["run"] for event in flow.events()} == {first}
    assert run(flow, "t-flow") == first
    flow.done()
    assert flow.report(flow.attempt()).code == 0
    second = run(flow, "t-flow")   # на той же ветке: законченный запуск не продолжается
    assert second != first
    assert {event["run"] for event in flow.events("engine/run.started")} == {first, second}
    assert "Correlation ID" not in flow.ah("workflow", "next").out


def test_show_prints_records_of_the_runs_it_is_asked_for(flow):
    first, second, third = finished(flow, 3)
    assert ids(flow) == [third]
    assert ids(flow, "--take", "2") == [second, third]
    assert ids(flow, "--take", "9") == [first, second, third]
    assert ids(flow, "--id", first) == [first]
    assert shown(flow, "--take", "2") == shown(flow, "--id", second) + shown(flow, "--id", third)
    unfinished = run(flow, "t-flow")
    assert ids(flow) == [unfinished]


@pytest.mark.parametrize("command", ["show", "export"])
def test_unknown_run_is_refused(flow, command):
    finished(flow, 1)
    assert flow.ah("workflow", "log", command, "--id", UNKNOWN).refused(2)


def test_archive_of_a_run_is_read_without_the_kit(flow):
    [name] = finished(flow, 1)
    archive = exported(flow)
    assert archive == flow.root / ".ah" / "export" / f"{name}.zip"
    found = files(archive)
    assert {path.partition("/")[0] for path in found} == {name}
    assert found[f"{name}/events.jsonl"] == "".join(shown(flow))
    texts = re.findall(r'"file": ?"([^"]+)"', found[f"{name}/events.jsonl"])
    assert LONG in {found[f"{name}/{path}"].strip() for path in texts}
    assert all(re.fullmatch(r"(outputs|data|workflow)/[\w.-]+(/[\w.-]+)*", path) and ".." not in path for path in texts)
    assert flow.git("status", "--porcelain") == ""
    archive.write_text("old", encoding="utf-8")
    assert files(exported(flow, "--id", name)) == found


def test_archive_of_several_runs_has_a_directory_for_each(flow):
    names = finished(flow, 3)[1:]
    archive = exported(flow, "--take", "2")
    assert re.fullmatch(r"2-runs-[\w.-]+\.zip", archive.name)
    assert {path.partition("/")[0] for path in files(archive)} == set(names)


def test_run_json_tells_what_ran_where_and_with_what(flow):
    flow.config({"workflows": {"t-flow": {"inputs": {"note": "preset"}}}})
    flow.commit("preset")
    name = run(flow, "t-flow")
    about = json.loads(files(exported(flow))[f"{name}/run.json"])
    assert (about["run"], about["kit"], about["workflow"], about["state"]) == (name, [VERSION], "t-flow", "waiting")
    assert set(about["system"]) == {"os", "python"}
    assert (about["inputs"]["note"], about["sources"]["note"]) == ("preset", "config")
    assert about["config"]["base"]["value"] == "main"
    assert "finished" not in about
    flow.done()
    assert flow.report(flow.attempt()).code == 0
    about = json.loads(files(exported(flow))[f"{name}/run.json"])
    assert (about["state"], about["started"] < about["finished"]) == ("succeeded", True)


def test_secret_is_in_no_file_of_the_archive(flow):
    flow.machine.write_config({"secrets": {"AH_FAKE_TOKEN": "s3cret-value"}})
    flow.workflow("t-secret", {"main": echo("s3cret-value")})
    run(flow, "t-secret")
    assert not any("s3cret-value" in text for text in files(exported(flow)).values())


def test_archive_has_the_task_the_rejected_report_and_every_version_of_the_data(flow):
    flow.workflow("t-plan", {
        "plan": {"writes": {"plan": "${{ .run.id }}"}, "steps": echo("plan")},
        "again": {"writes": {"plan": '${{ "plan.md" }}'}, "steps": echo("again")},
        "work": {"reads": {"plan": "optional"}, "gates": {"done-file": {"run": "test -f done.txt", "format": "exit-code"}},
                 "steps": [agent("t-plan.work/work", "t-plan.work/done-file")]},
    }, data={"plan": {"type": "string", "file": True}}, commit=False)
    flow.contract("t-plan.work/work", "  note: {type: string, description: Note}")
    flow.write("plan.md", "# The plan\n")
    flow.commit("plan")
    name = run(flow, "t-plan")
    assert flow.report(flow.attempt(), data={"note": "too early"}).code == 1
    flow.write("plan.md", "changed later\n")
    found = files(exported(flow))
    assert found[f"{name}/data/plan.1.md"].strip() == name
    assert found[f"{name}/data/plan.2.md"] == "# The plan\n"
    events = [json.loads(line) for line in found[f"{name}/events.jsonl"].splitlines()]
    texts = {event["type"]: event["data"] for event in events}
    assert "Do the work." in found[f"{name}/{texts['engine/agent.task.assigned']['text']['file']}"]
    assert "too early" in found[f"{name}/{texts['engine/agent.report.rejected']['report']['file']}"]
    assert texts["engine/agent.report.rejected"]["message"]
    versions = json.loads(found[f"{name}/run.json"])["data"]["plan"]
    assert [version["stage"] for version in versions] == ["plan", "again"]


def test_artifacts_are_the_outputs_of_actions_that_give_them(flow):
    opened = {"number": 7, "url": "https://x/pull/7", "created": False, "link": ""}
    flow.reply("git.fake", "open-change", {"status": "success", "data": opened})
    flow.workflow("t-change", {"main": [{"id": "open", "uses": "git.open-change", "with": {
        "branch": "feature/a", "base": "main", "title": "A", "slots": {}, "draft": True}}]})
    name = run(flow, "t-change")
    [artifact] = json.loads(files(exported(flow))[f"{name}/run.json"])["artifacts"]
    assert (artifact["kind"], artifact["output"]) == ("change", opened)
    assert (artifact["input"]["branch"], artifact["input"]["base"]) == ("feature/a", "main")


def test_answers_of_a_human_are_in_run_json(accepting):
    name = run(accepting, "t-accept")
    assert accepting.ah("workflow", "accept", "--changes", "rename").code == 0
    replies = json.loads(files(exported(accepting))[f"{name}/run.json"])["replies"]
    assert [reply["reply"]["text"] for reply in replies] == ["rename"]


def test_run_json_tells_who_moved_the_run(flow):
    name = run(flow, "t-flow")
    assert flow.ah("workflow", "cancel", "--reason", "restart").code == 0
    about = json.loads(files(exported(flow))[f"{name}/run.json"])
    assert "starter" not in about
    assert [(entry["command"], entry["source"], "session" in entry) for entry in about["commands"]] == [("cancel", "shell", False)]


def test_runs_of_the_task_in_ci_are_shown_and_exported(flow, tmp_path):
    [remote] = finished(flow, 1)
    shutil.copytree(flow.root / ".ah" / "state", tmp_path / "remote")
    assert flow.ah("workflow", "log", "prune").code == 0
    write_extension(flow.fake("cicd.fake"), {
        "id": "cicd.fake", "implements": "cicd", "run": "ext.py", "actions": ["logs"]})
    flow.reply("cicd.fake", "logs", {"status": "success", "data": {
        "states": [{"source": "ci:1", "path": str(tmp_path / "remote")}]}})
    flow.config({"cicd": {"path": str(flow.fake("cicd.fake"))}})
    flow.commit("ci")
    own = run(flow, "t-loud")
    assert ids(flow) == [own, remote]
    archive = exported(flow)
    assert archive.name == f"{own}.zip"
    assert {path.partition("/")[0] for path in files(archive)} == {own, remote}


def test_runs_of_this_machine_are_shown_when_the_others_are_out_of_reach(flow):
    write_extension(flow.fake("cicd.fake"), {
        "id": "cicd.fake", "implements": "cicd", "run": "ext.py", "actions": ["logs"]})
    flow.reply("cicd.fake", "logs", {"status": "error", "cause": "no token"})
    flow.config({"cicd": {"path": str(flow.fake("cicd.fake"))}})
    flow.commit("ci")
    [own] = finished(flow, 1)
    result = flow.ah("workflow", "log", "show")
    assert (result.code, {json.loads(line)["run"] for line in result.lines()}) == (0, {own})
    assert len(result.err.splitlines()) == 1 and "no token" in result.err
    result = flow.ah("workflow", "log", "export")
    assert (result.code, result.lines()) == (0, [f".ah/export/{own}.zip"])
    assert len(result.err.splitlines()) == 1 and "no token" in result.err


def test_prune_deletes_finished_runs_and_names_the_unfinished_one(flow):
    finished(flow, 3)
    unfinished = run(flow, "t-flow")
    archive = exported(flow, "--take", "4")
    before = open_storage(flow.root / ".ah" / "state", print).size()
    result = flow.ah("workflow", "log", "prune")
    assert result.code == 0
    first, *rest = result.lines()
    assert re.findall(r"\b\d+\b", first)[:2] == ["3", "0"]
    assert len(rest) == 1 and unfinished in rest[0] and "ah workflow cancel" in rest[0]
    assert ids(flow, "--take", "9") == [unfinished]
    assert open_storage(flow.root / ".ah" / "state", print).size() < before
    assert archive.is_file()
    assert flow.ah("workflow", "next").code == 0


def test_prune_keeps_the_last_finished_runs(flow):
    names = finished(flow, 3)
    unfinished = run(flow, "t-flow")
    assert flow.ah("workflow", "log", "prune", "--skip", "2").code == 0
    assert ids(flow, "--take", "9") == [*names[1:], unfinished]
    text = json.loads(next(line for line in shown(flow, "--id", names[1]) if '"sha256"' in line and "xxx" in line))
    assert text
    assert flow.ah("workflow", "log", "prune", "--skip", "5").code == 0
    assert ids(flow, "--take", "9") == [*names[1:], unfinished]


def test_state_of_all_tasks_is_in_the_main_clone_and_outlives_the_task(flow):
    [name] = finished(flow, 1)
    tree = flow.root.parent / "tree"
    flow.git("worktree", "add", "-q", "-b", "feature/b", str(tree))
    result = flow.machine.ah("workflow", "run", "t-loud", cwd=tree)
    assert result.code == 0, result.err
    flow.git("worktree", "remove", "--force", str(tree))
    flow.git("branch", "-D", "feature/b")
    branches = {json.loads(line)["run"]: json.loads(line)["branch"] for line in shown(flow, "--take", "2")}
    assert branches[name] == "main"
    assert sorted(branches.values()) == ["feature/b", "main"]


def test_doctor_advises_to_prune_a_large_journal(project):
    def found():
        return [line for line in project.ah("doctor").lines() if line.startswith("engine/journal-size")]

    state = project.root / ".ah" / "state"
    assert not found() and not state.exists()
    storage = open_storage(state, print)
    with storage.writing() as group:
        group.put("s", "k", 1)
    assert not found()
    for file in state.iterdir():
        with file.open("r+b") as data:
            data.truncate(600_000_000)
    [line] = found()
    assert "600 MB" in line and "ah workflow log prune" in line
