from __future__ import annotations

import argparse
from contextlib import suppress
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from functools import cached_property
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time

from agent_hook import agent, hooked, skill_call
from ci_common import change_env, forge, git, kit_stale, moment, msg
from executables import executable
from file_lock import Busy, locked
from manifest import ENTRY, TASK, common_dir, json_file, module_paths, session_folder, state_file, task_folder, tasks_dir
import pipeline_engine as engine
import facts_change
import facts_release
import facts_review
import pipeline_facts
from pipeline_state import Blocked, waiting, write_json
from process_config import fallback
import change_cost
import session_cost
import session_log
import text_data
import text_templates
from task_workspace import Workspace, dirty

NEXT = "./.harness/hooks/python.cmd .harness/kit/scripts/pipeline/pipeline-run.py next {}"
WATCH_SECONDS = 300
WATCH_DAYS = 14
WAIT_SECONDS = 100
STALL = 2
GATE_MARKS = ("OK   ", "SKIP ", "FAIL ", "ERR  ", "NONE ")

@dataclass(frozen=True)
class Step:
    id: str
    text: str
    terminal: bool = False
    head: str = ""
    anchor: str = ""
    report: dict | None = None
    poll: bool = False
    key: str = ""
    spec: dict | None = None


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


RUNNER = ("journals", "run")
DERIVED = ("branch", "change", "entry")


def session_dir(root: Path) -> Path:
    folder = session_folder(root)
    if folder is None:
        raise RuntimeError(msg("gate_session_unknown", root))
    folder.mkdir(parents=True, exist_ok=True)
    return folder


NOTIFICATION = "<task-notification>"


def heard_file(root: Path) -> Path:
    return tasks_dir(root) / ENTRY


def watch_file(root: Path, branch: str) -> Path:
    return Workspace(root).folder(branch) / "watch.json"


def runner(doc: dict) -> dict:
    return {key: value for key, value in doc.items() if key in RUNNER}


def load(root: Path) -> dict:
    path = state_file(root)
    state = {key: value for key, value in json_file(path).items() if key not in RUNNER} if path else {}
    if "clarify" in state:
        clarify = state.pop("clarify")
        state.setdefault("plan", {**clarify, "scope": bool(clarify.get("done"))})
        state.get("facts", {}).pop("clarify_asked", None)
    if state:
        data = json_file(task_folder(root) / TASK)
        state.update(branch=data["branch"], change=data.get("change", 0), entry={"base": data["base"], **data.get("terms", {})})
    return state


def save(root: Path, state: dict) -> None:
    path = state_file(root)
    if path is None:
        raise RuntimeError(msg("gate_session_unknown", root))
    path.parent.mkdir(parents=True, exist_ok=True)
    write_json(path, {**{key: value for key, value in state.items() if key not in (*DERIVED, *RUNNER)}, **runner(json_file(path))})


def state_lock(root: Path):
    folder = task_folder(root)
    return waiting(folder / "state.lock") if folder else suppress()


def live(root: Path) -> dict:
    state = load(root)
    return state if state.get("since") and not state.get("done") and not state.get("superseded") else {}


def closed(root: Path) -> dict:
    state = load(root)
    return state if state.get("done") else {}


def close(root: Path, state: dict) -> None:
    with state_lock(root):
        current = load(root)
        save(root, {**(current if current.get("since") else state), "done": now()})
    drop_release(root, state)


def drop_release(root: Path, state: dict) -> None:
    workspace = Workspace(root)
    if state.get("branch") and workspace.releasing(state["branch"]):
        workspace.released_folder(state["branch"])


def update(root: Path, change) -> dict:
    with state_lock(root):
        state = live(root)
        if state:
            change(state)
            save(root, state)
        return state


def forget(root: Path) -> None:
    heard_file(root).unlink(missing_ok=True)
    path = state_file(root)
    if path is None:
        return
    for item in (running_file(root), delegated_file(root)):
        item.unlink(missing_ok=True)
    state = load(root)
    with state_lock(root):
        kept = runner(json_file(path))
        if kept:
            write_json(path, kept)
        else:
            path.unlink(missing_ok=True)
    drop_release(root, state)


def pin(root: Path, state: dict, **fields) -> None:
    state.update(fields)
    update(root, lambda fresh: fresh.update(fields))


def fresh_state(agent: str) -> dict:
    return {"agent": agent, "since": now(), "acks": {}, "rounds": [], "agents": {}}


def engage(root: Path, agent: str, transcript: str = "") -> dict:
    state = live(root)
    if state and not state.get("agent"):
        pin(root, state, agent=hooked(agent).kind)
    if state:
        remember(root, state, transcript)
    return state


def remember(root: Path, state: dict, transcript: str) -> None:
    if session_log.noted(state, transcript):
        update(root, lambda fresh: session_log.noted(fresh, transcript))


pipeline_of = engine.pipeline_of
state_pipeline = engine.state_pipeline


def pipeline_steps(state: dict) -> list[dict]:
    return [step for _, step in engine.pairs(engine.stages(state_pipeline(state)))]


def next_command(state: dict, pipeline: str = "") -> str:
    return NEXT.format(pipeline or state_pipeline(state))


def launches(words: list[str]) -> bool:
    while words and (re.fullmatch(r"\w+=.*", words[0]) or re.search(r"(^|[/\\])(python[\d.]*|python\.cmd|py)$", words[0])
                     or words[0].startswith("-") and words[0] != "-"):
        words = words[1:]
    return (len(words) >= 3 and re.search(r"(^|[/\\])pipeline-run\.py$", words[0]) is not None
            and words[1] == "next" and words[2] in engine.entry_pipelines()
            and not any(word.split("=", 1)[0] in ("--report", "--delegate", "--call") for word in words))


def starts(command) -> bool:
    if isinstance(command, list):
        return launches([str(word) for word in command]) or any(starts(word) for word in command[1:]
                                                               if isinstance(word, str) and " " in word)
    lexer = shlex.shlex(str(command or ""), posix=True, punctuation_chars=True)
    lexer.whitespace_split = True
    lexer.commenters = ""
    try:
        words = list(lexer)
    except ValueError:
        return False
    segment: list[str] = []
    for word in [*words, ";"]:
        if set(word) <= set("();&|"):
            if launches(segment):
                return True
            segment = []
        else:
            segment.append(word)
    return False


def session_values(state: dict) -> dict:
    return {"GateCommand": next_command(state)}


def terms(state: dict) -> str:
    context = Course(state)
    return facts_change.terms(context) if pipeline_facts.produced(context.step_list, "task-branch") else ""


def reported(state: dict, outcome: str) -> str:
    return engine.render(engine.session("report"), {**session_values(state), "PipelineState": outcome})


def bound(workspace: Workspace, state: dict) -> dict | None:
    branch = state.get("branch", "")
    if not branch:
        return None
    if not workspace.record(branch).is_file():
        return {"branch": branch, "change": state.get("change", 0), "phase": "retired", "path": ""}
    return workspace.load(branch)


def switch(pattern: str) -> bool:
    return bool(re.fullmatch(pattern, ""))


def spoken(root: Path, prompt: str) -> dict | None:
    called = skill_call(prompt)
    if not called:
        return None
    spec = engine.skills()[called.group("skill")]
    words = prompt[called.end():].split()
    entry = {} if spec["pipeline"] == pipeline_of({}) else {"pipeline": spec["pipeline"]}
    while words and words[0].startswith("--"):
        flag, value = words[0][2:], "".join(words[1:2])
        if flag in spec["flags"] and switch(spec["flags"][flag]):
            entry[flag], words = "true", words[1:]
            continue
        if flag not in spec["flags"] or not re.fullmatch(spec["flags"][flag], value):
            return {"error": " ".join(words[:2])}
        entry[flag] = value
        words = words[2:]
    return entry


def entry_module(pipeline: str) -> None:
    module = engine.entry_of(pipeline).get("module")
    if module and module not in module_paths():
        raise RuntimeError(msg("gate_entry_module", engine.skill_of(pipeline), module))


def checked(heard: dict) -> dict:
    if "error" in heard:
        raise RuntimeError(msg("gate_entry_flag", heard["error"]))
    if "base" in heard:
        heard["base"] = "origin/" + heard["base"].removeprefix("origin/")
    entry_module(pipeline_of(heard))
    facts_change.planner({"entry": heard})
    return heard


def enter(root: Path, state: dict) -> dict:
    if state.get("spoken") is None:
        return state
    heard, known = checked(dict(state["spoken"])), state.get("entry", {})
    if pipeline_of(known) != pipeline_of(heard):
        leave = next_command(state, pipeline_of(known)) + " --leave"
        raise RuntimeError(msg("gate_entry_pipeline", engine.skill_of(pipeline_of(heard)), leave))
    if {**known, **heard} != known:
        raise RuntimeError(msg("gate_entry_bound", state["branch"], next_command(state) + " --leave"))
    update(root, lambda fresh: fresh.pop("spoken", None))
    state.pop("spoken", None)
    return state


def conditions(root: Path, flags: dict, heard: bool = True) -> dict:
    found, owner = heard_file(root), live(root)
    if heard and found.is_file() and not (owner and engine.entry_of(state_pipeline(owner))["workspace"] == "main"):
        return checked(json_file(found))
    return checked({key: value for key, value in flags.items() if value})


def attach(root: Path, data: dict) -> None:
    heard = heard_file(root)
    if not heard.is_file():
        return
    workspace = Workspace(root)
    folder = workspace.folder(data["branch"])
    with waiting(folder / "state.lock"):
        path = workspace.state(data["branch"])
        doc = json_file(path)
        if not (doc.get("since") and not doc.get("done") and not doc.get("superseded")):
            write_json(path, {**fresh_state(""), "heard": json_file(heard), **cleared(folder, path.parent, doc)})
    heard.unlink(missing_ok=True)


def cleared(folder: Path, session: Path, doc: dict) -> dict:
    session.mkdir(parents=True, exist_ok=True)
    for item in session.iterdir():
        if item.is_dir() and item.name != "runs":
            shutil.rmtree(item, ignore_errors=True)
        elif item.is_file():
            with suppress(OSError):
                item.unlink()
    try:
        with locked(folder / "runner.lock"):
            return {}
    except Busy:
        return {"run": doc["run"]} if "run" in doc else {}


def change_of(workspace: Workspace, data: dict, state: dict):
    number = int(data.get("change") or state.get("change") or 0)
    if number:
        pull = forge.change(number)
        if pull and not data.get("change") and data.get("phase") == "active":
            workspace.adopt(pull)
        return pull
    opened = workspace.open_changes(data["branch"])
    if len(opened) != 1:
        return None
    workspace.adopt(opened[0])
    pin(workspace.root, state, change=opened[0].number)
    return opened[0]


def watching(root: Path, branch: str) -> bool:
    beat = json_file(watch_file(root, branch)).get("beat", "")
    return bool(beat) and time.time() - moment(beat) < 3 * WATCH_SECONDS


def report(flow: "Session", pull, known: bool | None, outcome: str) -> dict:
    state = flow.state
    found = {"PipelineState": outcome, "EntryTerms": terms(state),
             "ChangeLink": forge.change_link(pull.number) if pull else str(state.get("change") or "-"),
             "ReviewVerdicts": msg("value_unavailable")}
    for fact in pipeline_facts.reported(flow.step_list):
        found.update(fact.report(flow, known))
    return found


def final(flow: "Session", kind: str, pull, known: bool | None, outcome: str, **fields) -> Step:
    return Step(kind, reported(flow.state, outcome), terminal=True, anchor=outcome,
                report=report(flow, pull, known, outcome), **fields)


def summary(root: Path, state: dict, text: str) -> str:
    if not text.strip():
        raise RuntimeError(msg("gate_report_empty"))
    step = evaluate(root, state, reporting=True)
    if step.report is None:
        raise RuntimeError(msg("gate_report_none"))
    text = text_templates.render("report/session", {**step.report, "SessionSummary": text_data.inert(text.strip()),
                                                    **session_cost.cost(session_log.transcript(state), session_log.runner(state))})
    if step.anchor:
        close(root, state)
    return text


def key_of(step: Step) -> str:
    return (step.key or step.id) + ":" + (step.head or "-")


def place_of(step: Step) -> str:
    return (step.key or step.id) + "/" + step.id


def progress(root: Path, state: dict) -> str:
    data = bound(Workspace(root), state) if state.get("branch") else None
    tree = data["path"] if data and data["path"] and Path(data["path"]).is_dir() else str(root)
    index = Path(tree, git("rev-parse", "--git-path", "index", cwd=tree, check=False) or "index")
    with tempfile.TemporaryDirectory() as folder:
        env = {**os.environ, "GIT_INDEX_FILE": str(Path(folder, "index"))}
        if index.is_file():
            shutil.copyfile(index, env["GIT_INDEX_FILE"])
        git("add", "-A", cwd=tree, env=env, check=False)
        return git("write-tree", cwd=tree, env=env, check=False)


def stalled(state: dict, step: Step) -> bool:
    stall = state.get("stall", {})
    return stall.get("key") == place_of(step) and stall.get("count", 0) >= STALL


class Course:

    def __init__(self, state: dict):
        self.state = state
        self.pipeline = state_pipeline(state)
        self.stages = engine.stages(self.pipeline)
        self.steps = engine.pairs(self.stages)

    @property
    def step_list(self) -> list[dict]:
        return [step for _, step in self.steps]

    def step_of(self, fact: str) -> dict:
        return next((step for step in self.step_list if fact in step.get("done", [])), {})


class Session(Course):

    VALUES = ("GateCommand", "StepKey", "StepDoc")

    def __init__(self, root: Path, state: dict):
        super().__init__(state)
        self.root = root
        self.focus = None
        self.origin = ""
        self.cache: dict = {}

    head = ""
    path = None
    bound = True

    @classmethod
    def open(cls, root: Path, state: dict, workspace: Workspace | None = None) -> "Session":
        return cls(root, state)

    @cached_property
    def pull(self):
        return facts_release.release_change(self) if pipeline_facts.produced(self.step_list, "release-pr") else None

    @property
    def subject(self):
        return self.focus or self.pull

    @cached_property
    def offer(self) -> "Offer":
        return Offer.of(self.pipeline)

    def memo(self, key, factory):
        if key not in self.cache:
            self.cache[key] = factory()
        return self.cache[key]

    def now(self) -> str:
        return now()

    def clock(self) -> float:
        return time.time()

    def session_file(self, name: str) -> Path:
        return session_dir(self.root) / name

    def watching(self, branch: str) -> bool:
        return watching(self.root, branch)

    def remembered(self, name: str, default=None):
        return self.state.get("facts", {}).get(name, default)

    def keep(self, **fields) -> None:
        pin(self.root, self.state, facts={**self.state.get("facts", {}), **fields})

    def apply(self, change) -> None:
        update(self.root, change)
        change(self.state)

    def restart(self) -> None:
        def clear(fresh: dict) -> None:
            fresh.pop("facts", None)
            fresh["acks"] = {}

        self.apply(clear)

    def renewed(self) -> "Session":
        return type(self).open(self.root, self.state)

    def ack(self, stage: dict, step: dict) -> dict:
        return self.state["acks"].get(engine.key(stage, step), {})

    def values(self, step: dict, **extra) -> dict:
        found = {**session_values(self.state), "StepKey": step["id"], "StepDoc": step["doc"]}
        if pipeline_facts.produced(self.step_list, "release-pr"):
            found.update(facts_release.release_values(self))
        return {**found, **extra}

    def final(self, kind: str, outcome: str, **fields) -> Step:
        return final(self, kind, self.pull, True, outcome, **fields)

    def answer(self, stage: dict, step: dict, outcome: pipeline_facts.Outcome) -> Step:
        head = self.head if outcome.head is None else outcome.head
        spec = engine.variant(step, outcome.variant) if outcome.variant else {}
        if outcome.kind == "end":
            reason = engine.render(spec, {**self.values(step), **outcome.values}) if spec else outcome.reason
            return self.final(outcome.verdict, reason, head=head)
        text = engine.render(spec, {**self.values(step), **outcome.values})
        waiting = outcome.kind == "wait"
        return Step(spec.get("id", step["id"]), text + ("\n" + outcome.tail if outcome.tail else ""),
                    terminal=outcome.kind == "pause", head=head,
                    poll=waiting if outcome.poll is None else outcome.poll, key=engine.key(stage, step), spec=spec)

    def outcome(self, stage: dict, step: dict) -> pipeline_facts.Outcome | None:
        known = pipeline_facts.checked(step)
        for fact in known:
            found = fact.check(self, stage, step)
            if found is not None:
                return self.executor(stage, step) if found.kind == "executor" else found
        return None if known else self.executor(stage, step)

    def evaluate(self, stage: dict, step: dict) -> Step | None:
        found = self.outcome(stage, step)
        return None if found is None else self.answer(stage, step, found)

    def executor(self, stage: dict, step: dict) -> pipeline_facts.Outcome | None:
        kind = step["executor"]
        ack = self.ack(stage, step)
        if kind == "script":
            if "command" not in step or ack.get("head") == self.head and ack.get("ok"):
                return None
            return pipeline_facts.act("command", tail=ack.get("tail", ""))
        if kind == "agent":
            if ack.get("head") == self.head:
                return None
            return pipeline_facts.act("ack")
        return None

    def walk(self, found: list[tuple[dict, dict]]) -> Step | None:
        return engine.walk(found, self.evaluate)

    def walk_pipeline(self, name: str) -> Step | None:
        return self.walk(engine.pairs(engine.stages(name)))

    def prepare(self) -> None:
        if self.bound and pipeline_facts.produced(self.step_list, "reviewed"):
            facts_review.round_result(self)

    def route(self) -> Step | None:
        return facts_release.follow_detour(self) if "detour" in self.offer.actions else None

    def settled(self) -> Step | None:
        for index, (stage, step) in enumerate(self.steps):
            if "merged" not in step.get("done", []):
                continue
            found = facts_review.settled(self)
            if isinstance(found, pipeline_facts.Outcome):
                return self.answer(stage, step, found)
            if found:
                return self.walk(self.steps[index + 1:])
        return None

    def next(self) -> Step:
        self.prepare()
        found = self.route() or self.walk(self.steps)
        if found:
            return self.settled() or found
        return self.final("done", msg("gate_outcome_done"))

    def closing(self, reporting: bool) -> Step | None:
        return None

    def report_parts(self) -> tuple:
        return self.pull, None

    def flagged(self, args: argparse.Namespace) -> list[pipeline_facts.Action]:
        known = pipeline_facts.actions()
        return [known[name] for name in self.offer.triggered
                if any(getattr(args, flag) for flag, _ in known[name].flags)]

    def act(self, args: argparse.Namespace) -> dict:
        raise NotImplementedError


class TaskSession(Session):

    VALUES = (*Session.VALUES, "Head", "WorkTree")

    def __init__(self, root: Path, state: dict, workspace: Workspace, data: dict | None):
        super().__init__(root, state)
        self.workspace, self.data = workspace, data
        self.path = Path(data["path"]) if data else None
        self.bound = bool(data)

    @classmethod
    def open(cls, root: Path, state: dict, workspace: Workspace | None = None) -> "TaskSession":
        workspace = workspace or Workspace(root)
        return cls(root, state, workspace, bound(workspace, state))

    @cached_property
    def head(self) -> str:
        return git("rev-parse", "HEAD", cwd=self.path) if self.path else ""

    @cached_property
    def dirty(self) -> bool:
        return dirty(self.path)

    @cached_property
    def committed(self) -> bool:
        return git("rev-list", "--count", (self.data.get("fork") or self.data["base"]) + "..HEAD", cwd=self.path) != "0"

    @cached_property
    def pull(self):
        return change_of(self.workspace, self.data, self.state)

    def values(self, step: dict, **extra) -> dict:
        return super().values(step, Head=self.head[:9], WorkTree=self.path, **extra)

    def placed_kit(self) -> None:
        if self.path and kit_stale(str(self.path)):
            self.workspace.placed(self.path)

    def next(self) -> Step:
        try:
            self.placed_kit()
        except Blocked as error:
            return self.final("blocked", str(error))
        return super().next()

    def cost(self, flag: str, key: object, write) -> None:
        if change_cost.pending(self.state):
            print(msg("cost_journal_missing"), file=sys.stderr)
            return
        try:
            write()
        except (forge.ForgeError, OSError, ValueError) as error:
            print(msg("gate_cost_unwritten", error), file=sys.stderr)
            return
        self.state = update(self.root, lambda fresh: fresh.update({flag: key})) or self.state

    def closing(self, reporting: bool) -> Step | None:
        data = self.data
        if not (data and (data.get("phase") == "retired" or not data["path"] or not Path(data["path"]).is_dir())):
            return None
        if not reporting:
            return final(self, "done", None, False, msg("gate_outcome_done"))
        try:
            return self.final("done", msg("gate_outcome_done"))
        except forge.ForgeError:
            return final(self, "done", None, None, msg("gate_outcome_done"))

    def report_parts(self) -> tuple:
        return (self.pull, True) if self.data else (None, False)

    @classmethod
    def guard(cls, root: Path, state: dict, paths: list[Path]) -> str:
        workspace = Workspace(root)
        data = bound(workspace, state)
        if data and data["path"] and paths and all(path.resolve().is_relative_to(workspace.session_dir(data).resolve())
                                                   for path in paths):
            return ""
        folder = Path(data["path"]).resolve() if data and data["path"] else None
        folders = [workspace.main] + ([folder] if folder else [])
        if paths and not any(path.resolve().is_relative_to(place) for path in paths for place in folders):
            return ""
        flow = cls(root, state, workspace, data)
        if data and not data["path"]:
            return ""
        for stage, step in flow.steps:
            if not step.get("guard"):
                continue
            found = flow.outcome(stage, step)
            if found is None or engine.variant(step, found.variant).get("edits"):
                continue
            return flow.answer(stage, step, found).text
        if paths and not all(path.resolve().is_relative_to(folder) for path in paths):
            return engine.render(engine.session("wrong-copy"), {"WorkTree": data["path"]})
        return ""

    def act(self, args: argparse.Namespace) -> dict:
        root, state, offer, data = self.root, self.state, self.offer, self.data
        if (args.done or args.run) and not (data and data["path"]):
            unbound = TaskSession(root, state, self.workspace, None)
            raise RuntimeError(engine.walk((pair for pair in unbound.steps if pair[1].get("guard")), unbound.evaluate).text)
        offer.validate(self.pipeline, args)
        head = git("rev-parse", "HEAD", cwd=Path(data["path"])) if args.done or args.run else ""
        if args.done:
            for fact in pipeline_facts.facts(offer.acks[args.done][1]):
                if fact.done:
                    fact.done(self)
        actions = pipeline_facts.actions()
        changes = [found.run(self, None, args, head=head) for found in self.flagged(args)]
        if args.run in offer.runs and not offer.free(args.run):
            step = self.next()
            spec = owned(step, args.run)
            changes.append(actions[spec.get("action", args.run)].run(self, step, args, head=head))
        elif args.run in offer.runs:
            spec = offer.runs[args.run][0]
            changes.append(actions[spec.get("action", args.run)].run(self, None, args, head=head))
        if args.run in offer.commands:
            stage, step = offer.commands[args.run]
            name = engine.key(stage, step)
            green = state["acks"].get(name, {}).get("green", "")
            self.placed_kit()
            clean = not dirty(Path(data["path"]))
            outcome = run_command(step, data, self.session_file(f"{args.run}.log"), green,
                                  state.get("entry", {}).get("checks") == "local")
            changes.append(lambda fresh: fresh["acks"].update(
                {name: {"head": head, **outcome, "green": head if outcome["ok"] and clean else green}}))

        def change(fresh: dict) -> None:
            if args.done:
                stage, step = offer.acks[args.done]
                fresh["acks"][engine.key(stage, step)] = {"head": head}
            for item in changes:
                if item:
                    item(fresh)

        return update(root, change)


class MainSession(Session):

    @classmethod
    def guard(cls, root: Path, state: dict, paths: list[Path]) -> str:
        workspace = Workspace(root)
        inside = [path for path in paths if path.resolve().is_relative_to(workspace.main)
                  and not path.resolve().is_relative_to(workspace.directory)]
        return msg("gate_main_edit") if inside else ""

    def act(self, args: argparse.Namespace) -> dict:
        self.offer.validate(self.pipeline, args)
        flagged = self.flagged(args)
        if args.done or args.run or flagged:
            self.marked(args, flagged)
        return live(self.root)

    def marked(self, args: argparse.Namespace, flagged: list[pipeline_facts.Action]) -> None:
        step = self.next()
        if args.done:
            wanted = self.offer.marks[args.done]
            declaring = [(stage, item) for stage, item in self.steps
                         if any(value.get("ack") == args.done for value in item.get("prompts", {}).values())]
            at = step.key if any(engine.key(*pair) == step.key for pair in self.steps) else self.origin
            position = next((index for index, pair in enumerate(self.steps) if engine.key(*pair) == at), None)
            if position is not None and declaring and all(self.steps.index(pair) < position for pair in declaring):
                return
            if not step.spec or step.spec.get("ack") != args.done:
                raise RuntimeError(msg("gate_mark_early", " / ".join(wanted)) + "\n" + step.text)
            update(self.root, lambda fresh: fresh["acks"].update({step.key: {"head": step.head}}))
            return
        if flagged:
            for found in flagged:
                found.run(self, step, args)
            return
        spec = owned(step, args.run)
        pipeline_facts.actions()[spec.get("action", args.run)].run(self, step, args)


SESSIONS = {"task": TaskSession, "main": MainSession}


def session_kind(state: dict) -> type[Session]:
    return SESSIONS[engine.entry_of(state_pipeline(state))["workspace"]]


def session_for(root: Path, state: dict, workspace: Workspace | None = None) -> Session:
    return session_kind(state).open(root, state, workspace)


def waited(root: Path, state: dict, args: argparse.Namespace) -> Step:
    wait = (fallback("waitMinutes") + fallback("pollMinutes")) * 60 if args.background else WAIT_SECONDS
    deadline, poll = time.time() + wait, min(fallback("pollMinutes") * 60, wait / 4)
    step = evaluate(root, state)
    while args.wait and step.poll and time.time() < deadline:
        time.sleep(max(1.0, min(poll, deadline - time.time())))
        step = evaluate(root, state)
    if args.background and step.poll:
        step = replace(step, text=step.text + "\n\n" + msg("gate_wait_timeout", round(wait / 60)))
    return step


def evaluate(root: Path, state: dict, reporting: bool = False) -> Step:
    flow = session_for(root, state)
    closing = flow.closing(reporting)
    if closing:
        return closing
    try:
        step = flow.next()
        if reporting and step.report is None and stalled(state, step):
            pull, known = flow.report_parts()
            step = replace(step, report=report(flow, pull, known, msg("gate_stall", step.id, STALL, next_command(state) + " --leave")))
        return step
    except forge.ForgeError as error:
        return Step("forge", msg("gate_forge_paused", error), terminal=True, head=flow.head)


def before_edit(root: Path, state: dict, paths: list[Path]) -> str:
    return session_kind(state).guard(root, state, paths)


def delegation(state: dict) -> str:
    doc = engine.entry_of(state_pipeline(state)).get("delegate")
    if not doc:
        return ""
    return engine.render(engine.session("delegate"), {**session_values(state), "DelegateDoc": doc})


def renew(root: Path, entry: dict) -> None:
    delegated_file(root).unlink(missing_ok=True)
    write_json(heard_file(root), entry)
    with state_lock(root):
        save(root, {**load(root), "superseded": now()})


def call(root: Path, text: str) -> dict | None:
    entry = spoken(root, text)
    if entry is None:
        raise RuntimeError(msg("gate_session_unknown", root))
    checked(dict(entry))
    current = live(root)
    if (closed(root) or awaiting(current)) and root.resolve() == Workspace(root).main:
        renew(root, entry)
    elif current:
        return entry
    else:
        heard_file(root).parent.mkdir(parents=True, exist_ok=True)
        write_json(heard_file(root), entry)
    return None


def on_prompt(root: Path, transcript: str = "", prompt: str = "") -> str:
    human = not prompt.lstrip().startswith(NOTIFICATION)
    entry = spoken(root, prompt)
    ended, current = closed(root), live(root)
    if entry is not None and human and (ended or awaiting(current)) and root.resolve() == Workspace(root).main:
        if "error" in entry:
            return msg("gate_entry_flag", entry["error"])
        renew(root, entry)
        return ""
    if ended and human and not ended.get("superseded"):
        delegated_file(root).unlink(missing_ok=True)
        return delegation(ended)
    if entry is not None and not current:
        heard_file(root).parent.mkdir(parents=True, exist_ok=True)
        write_json(heard_file(root), entry)

    def heard(state: dict) -> None:
        if entry is not None:
            state["spoken"] = entry
        if human:
            state.pop("stall", None)
            state.pop("muted", None)
            if pipeline_facts.produced(pipeline_steps(state), "planned"):
                facts_change.answered(state)
            facts_review.heard(state)
        session_log.noted(state, transcript)

    if current:
        update(root, heard)
    return ""


def awaiting(state: dict) -> bool:
    return bool(state.get("readied")) and state.get("entry", {}).get("merge") != "agent"


def after_close(root: Path, starting: bool, paths: list[Path]) -> str:
    state = closed(root)
    if not state or delegating(root) or state.get("superseded"):
        return ""
    if starting:
        return delegation(state)
    places = [Path(item["worktree"]).resolve() for item in Workspace(root).worktrees() if item.get("worktree")]
    inside = [path for path in paths if any(path.resolve().is_relative_to(place) for place in places)]
    return delegation(state) if inside else ""


def inherited(state: dict) -> str:
    entry = state.get("entry", {})
    skill = engine.skill_of(pipeline_of(entry))
    known = engine.skills()[skill]["flags"]
    flags = []
    for flag in (flag for flag in known if flag in entry):
        if switch(known[flag]):
            flags += [f"--{flag}"] if entry[flag] == "true" else []
        else:
            value = str(entry[flag])
            flags.append(f"--{flag} {value.removeprefix('origin/') if flag == 'base' else value}")

    return " ".join([agent(state.get("agent", "")).provider["skillPrefix"] + skill, *flags])


def alive(pid: int) -> bool:
    if not pid:
        return False
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes

        api = ctypes.WinDLL("kernel32", use_last_error=True)
        api.OpenProcess.restype, api.OpenProcess.argtypes = wintypes.HANDLE, [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        handle = api.OpenProcess(0x1000, False, pid)
        if not handle:
            return False
        code = wintypes.DWORD()
        try:
            return bool(api.GetExitCodeProcess(handle, ctypes.byref(code))) and code.value == 259
        finally:
            api.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except (OSError, ValueError):
        return False
    return True


def delegated_file(root: Path) -> Path:
    return session_dir(root) / "delegate.md"


def delegating(root: Path) -> bool:
    return delegated_file(root).is_file()


def delegate(root: Path, path: str) -> int:
    prompt = delegated_file(root)
    try:
        body = Path(path).read_text(encoding="utf-8").strip()
    except OSError as error:
        raise RuntimeError(msg("gate_delegate_unread", path, error.strerror or error)) from None
    if not body or body.split()[0].startswith("--"):
        raise RuntimeError(msg("gate_delegate_body", path))
    if prompt.is_file() and prompt.read_text(encoding="utf-8").endswith("\n\n" + body):
        state = load(root)
        if session_log.journaled(state):
            print(session_log.subagent_answered(session_log.runner(state), session_log.session_journal(state), str(prompt))[1])
        prompt.unlink()
        return 0
    state = closed(root)
    if not state:
        raise RuntimeError(msg("gate_delegate_open"))
    if session_log.journaled(state):
        session_log.session_journal(state)
    heard = {**(json_file(heard_file(root)) if heard_file(root).is_file() else state.get("heard", {})), "worktree": "true"}
    write_json(heard_file(root), heard)
    session_log.issue(prompt, inherited({**state, "entry": heard}) + "\n\n" + body, state)
    print(msg("gate_delegate_prompt", prompt))
    return 0


def running_file(root: Path) -> Path:
    return session_dir(root) / "running.json"


def running(root: Path) -> bool:
    marker = running_file(root)
    pid = int(json_file(marker).get("pid") or 0)
    if not pid or alive(pid):
        return bool(pid)
    marker.unlink(missing_ok=True)
    return False


def on_stop(root: Path, state: dict, transcript: str = "") -> str:
    remember(root, state, transcript)
    if running(root) or session_log.subagent_pending(state):
        return ""
    step = evaluate(root, state)
    key = key_of(step)
    if step.terminal and step.id == "done" and state.get("reported") == key:
        close(root, state)
        return ""
    reply, moved = [], "" if step.terminal else progress(root, state)

    def change(fresh: dict) -> None:
        fresh["stopped"] = now()
        if step.terminal:
            reply.append("" if fresh.get("reported") == key else step.text)
            fresh["reported"] = key
            return
        stall, place = fresh.get("stall", {}), place_of(step)
        same = stall.get("key") == place and stall.get("progress") == moved
        if fresh.get("muted") == place and stall.get("progress", moved) == moved:
            return
        fresh.pop("muted", None)
        count = stall.get("count", 0) + 1 if same else 1
        fresh["stall"] = {"key": place, "count": count, "progress": moved}
        told = ""
        if count == STALL:
            fresh["muted"] = place
            told = "\n\n" + reported(fresh, msg("gate_stall", step.id, STALL, next_command(state) + " --leave"))
        reply.append(step.text + told)

    update(root, change)
    return reply[0] if reply else ""


def resolve(root: Path, text: str = "") -> dict:
    if os.environ.get("HARNESS_AGENT_RUN"):
        raise RuntimeError(msg("gate_agent_run"))
    entry = call(root, text) if text else None
    state = live(root)
    if state:
        return {**state, "spoken": entry} if entry is not None else state
    if not heard_file(root).is_file():
        raise RuntimeError(msg("gate_session_unknown", root))
    given = conditions(root, {})
    if engine.entry_of(pipeline_of(given))["workspace"] != "main":
        return {**fresh_state(""), "entry": given}
    workspace = Workspace(root)
    if root.resolve() != workspace.main:
        raise RuntimeError(msg("gate_session_unknown", root))
    attach(root, workspace.release(given))
    return live(workspace.main)


def run_command(step: dict, data: dict, log: Path, green: str = "", full: bool = False) -> dict:
    command = [executable(part) if part == "python3" else part for part in step["command"] if not full or part != "--change"]
    if step.get("base"):
        command += ["--base", data["base"]]
    if step.get("since") and green:
        command += ["--since", green]
    env = dict(os.environ)
    change = forge.change(int(data["change"])) if data.get("change") else None
    if change is not None:
        env.update(change_env(change))
    with log.open("w", encoding="utf-8") as handle:
        code = subprocess.run(command, cwd=data["path"], env=env, stdout=handle, stderr=subprocess.STDOUT,
                              check=False).returncode
    lines = log.read_text(encoding="utf-8", errors="replace").splitlines()
    print("\n".join(lines[-15:]))
    end = max((index for index, line in enumerate(lines) if line.startswith(GATE_MARKS)), default=-1)
    start = end
    while start > 0 and lines[start - 1].startswith(GATE_MARKS):
        start -= 1
    failed = [line for line in lines[start:end + 1] if line.startswith(("FAIL ", "ERR "))] if end >= 0 else []
    tail = "\n".join([*failed, str(log)]) if failed else "\n".join(lines[-15:]) if code else ""
    return {"ok": code == 0, "tail": tail}


@dataclass(frozen=True)
class Offer:

    acks: dict[str, tuple[dict, dict]]
    marks: dict[str, list[str]]
    runs: dict[str, list[dict]]
    commands: dict[str, tuple[dict, dict]]
    detours: list[str]
    actions: tuple[str, ...]
    triggered: tuple[str, ...]

    @classmethod
    def of(cls, pipeline: str) -> "Offer":
        acks, commands = {}, {}
        for stage, step in engine.pairs(engine.stages(pipeline)):
            if step["executor"] == "agent" and not pipeline_facts.checked(step):
                acks[step["id"]] = (stage, step)
            if step["executor"] == "script" and step.get("command"):
                commands[step["id"]] = (stage, step)
        marks: dict[str, list[str]] = {}
        runs: dict[str, list[dict]] = {}
        detours, named, triggered = [], {}, {}
        for stage, step, _, spec in engine.declared(pipeline):
            if spec.get("ack"):
                marks.setdefault(spec["ack"], []).append(spec.get("id", step["id"]))
            if spec.get("run"):
                runs.setdefault(spec["run"], []).append(spec)
            if spec.get("detour"):
                detours.append(spec.get("id", step["id"]))
            if spec.get("action") or spec.get("run"):
                named[spec.get("action") or spec["run"]] = True
                if not spec.get("run"):
                    triggered[spec["action"]] = True
            for fact in pipeline_facts.checked(step):
                if fact.action:
                    named[fact.action] = triggered[fact.action] = True
        return cls(acks, marks, runs, commands, list(dict.fromkeys(detours)), tuple(named), tuple(triggered))

    def names(self) -> list[str]:
        return [*self.acks, *self.marks]

    def run_names(self) -> list[str]:
        return [*self.runs, *self.commands]

    def free(self, run: str) -> bool:
        actions = pipeline_facts.actions()
        return run in self.commands or all(not actions[spec.get("action", run)].owned for spec in self.runs.get(run, []))

    def validate(self, pipeline: str, args: argparse.Namespace) -> None:
        known = pipeline_facts.actions()
        offered = {flag for name in self.actions for flag, _ in known[name].flags}
        foreign = [f"--{flag}" for found in known.values() for flag, _ in found.flags
                   if flag not in offered and getattr(args, flag)]
        if foreign:
            raise RuntimeError(msg("gate_flag_foreign", pipeline, ", ".join(foreign)))
        forms = {"--done": sorted(self.names()), "--run": self.run_names()}
        for flag, step in (("--done", args.done), ("--run", args.run)):
            if step and step not in forms[flag]:
                fits = [f"{other} {step}" for other, found in forms.items() if step in found]
                every = [f"{other} {name}" for other, found in forms.items() for name in found]
                raise RuntimeError(msg("gate_step_unknown", step, flag, ", ".join(fits or every)))


def answered(flow: "Session", text: str) -> None:
    name = (flow.next().key or "").rpartition("/")[2]
    journal = session_log.session_journal(flow.state) if session_log.journaled(flow.state) else ""
    found = session_log.runner(flow.state)
    pairs = found.subagents(session_log.subagent_items(found, journal)) if journal else []

    def done(item: dict) -> bool:
        if journal:
            return bool(session_log.subagent_reply(pairs, item["prompt"]))
        return bool(session_log.recorded_answer(flow.state.get("answers", {}), item["response"]))

    if name in facts_change.REPORTED:
        prompt, target = facts_change.issued(flow, name), facts_change.edit_files(flow, name)[1]
        target = None if journal and done({"prompt": str(prompt)}) else target
    else:
        plan = flow.workspace.review(flow.data, flow.head) / "round.json" if isinstance(flow, TaskSession) and flow.data else Path()
        prompt, target = next(((Path(item["prompt"]), Path(item["response"])) for item in json_file(plan).get("passes", [])
                               if not done(item)), (None, None))
    if target is None or not text.strip():
        raise RuntimeError(msg("gate_answer_none"))
    if journal:
        raise RuntimeError(msg("gate_subagent_unjournaled", journal, prompt))
    target.write_text(text.strip() + "\n", encoding="utf-8")
    pin(flow.root, flow.state, answers={**flow.state.get("answers", {}), str(target): session_log.answer_digest(text)})
    print(target)


def owned(step: Step, run: str) -> dict:
    if not step.spec or step.spec.get("run") != run:
        raise RuntimeError(msg("gate_owned_early", run) + "\n" + step.text)
    return step.spec


def cli(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="pipeline-run.py next")
    parser.add_argument("pipeline", choices=engine.entry_pipelines())
    acting = parser.add_mutually_exclusive_group()
    acting.add_argument("--done", default="")
    acting.add_argument("--run", default="", metavar="STEP")
    acting.add_argument("--leave", action="store_true")
    for found in pipeline_facts.actions().values():
        for flag, options in found.flags:
            parser.add_argument("--" + flag, **options)
    parser.add_argument("--wait", action="store_true")
    parser.add_argument("--background", action="store_true")
    parser.add_argument("--report", type=argparse.FileType("r", encoding="utf-8"), metavar="FILE")
    parser.add_argument("--delegate", default="", metavar="FILE")
    parser.add_argument("--call", default="", metavar="TEXT")
    args = parser.parse_args(argv)
    root = Path(git("rev-parse", "--show-toplevel", cwd=Path.cwd()))
    try:
        if args.delegate:
            return delegate(root, args.delegate)
        state = resolve(root, args.call)
        if args.report:
            print(summary(root, state, args.report.read()))
            return 0
        if args.leave:
            forget(root)
            return 0
        state = enter(root, state)
        if args.pipeline != state_pipeline(state) and args.pipeline != pipeline_of({}):
            entry_module(args.pipeline)
            if state.get("branch"):
                raise RuntimeError(msg("gate_entry_bound", state["branch"], next_command(state) + " --leave"))
            pin(root, state, entry={**state.get("entry", {}), "pipeline": args.pipeline})
        marker = running_file(root) if session_folder(root) and not running(root) else None
        if marker:
            write_json(marker, {"pid": os.getpid()})
        try:
            piped_answer = "-" in args.answer
            if piped_answer:
                args.answer.remove("-")
                answered(session_for(root, state), sys.stdin.read())
            state = session_for(root, state).act(args) or state
            if args.done or args.run or piped_answer or any(getattr(args, flag) for found in pipeline_facts.actions().values()
                                                            for flag, _ in found.flags):
                update(root, lambda fresh: fresh.pop("stall", None))
            print(waited(root, state, args).text)
        finally:
            if marker and json_file(marker).get("pid") == os.getpid():
                marker.unlink(missing_ok=True)
        return 0
    except (RuntimeError, OSError, ValueError, KeyError, forge.ForgeError) as error:
        print(msg("gate_failed", error), file=sys.stderr)
        return 1


def released(log: Path) -> None:
    sys.stdout.flush()
    sys.stderr.flush()
    if log.is_file() and os.path.samestat(os.fstat(1), log.stat()):
        blank = os.open(os.devnull, os.O_WRONLY)
        for stream in (1, 2):
            os.dup2(blank, stream)
        os.close(blank)


def await_merge(root: Path, branch: str, detach: bool) -> int:
    main = common_dir(root).parent
    if watching(root, branch):
        print(msg("gate_watch_running", branch))
        return 0
    own = Workspace(root)
    data = own.read(branch)
    if not data["change"]:
        raise RuntimeError(msg("workspace_merge_required", branch))
    log = own.session_dir(data) / "watch.log"
    if detach:
        flags = {"start_new_session": True} if os.name != "nt" else {
            "creationflags": subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP}
        log.parent.mkdir(parents=True, exist_ok=True)
        with log.open("a", encoding="utf-8") as handle:
            subprocess.Popen([sys.executable, str(Path(__file__).parent / "pipeline" / "task-worktree.py"), "await-merge",
                              branch, "--root", str(root)],
                             cwd=main, stdin=subprocess.DEVNULL, stdout=handle, stderr=handle, **flags)
        print(msg("gate_watch_started", branch, log))
        return 0
    beat = watch_file(root, branch)
    stop = time.time() + WATCH_DAYS * 86400
    try:
        while time.time() < stop:
            write_json(beat, {"pid": os.getpid(), "beat": now()})
            try:
                pull = forge.change(data["change"])
            except forge.ForgeError:
                pull = None
            workspace = Workspace(main)
            if pull and pull.state == "merged" and workspace.unfinished(branch):
                time.sleep(WATCH_SECONDS)
                continue
            if pull and pull.state in ("merged", "closed"):
                if pull.state == "merged":
                    beat.unlink(missing_ok=True)
                    released(log)
                    print(workspace.cleanup(branch, observed=pull), flush=True)
                return 0
            time.sleep(WATCH_SECONDS)
        return 1
    finally:
        beat.unlink(missing_ok=True)
