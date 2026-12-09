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
import subprocess
import sys
import time

from agent_hook import harness_root, session_file, sessions_dir, skill_call
from ci_common import change_env, forge, git, kit_stale, log_tail, moment, msg
from executables import executable
from manifest import module_paths
import pipeline_engine as engine
import facts_change
import facts_release
import facts_review
import pipeline_facts
from pipeline_state import Blocked, digest, locked, write_json
from process_config import fallback
import change_cost
import session_cost
import text_data
import text_templates
from task_workspace import Workspace, dirty

NEXT = "./.harness/hooks/python.cmd .harness/kit/scripts/pipeline/pipeline-run.py next {} --session {}"
WATCH_SECONDS = 300
WATCH_DAYS = 14
WAIT_SECONDS = 100
STALL = 3
BACKGROUND_HOURS = 2
PIPELINE_COMMANDS = ("pipeline-run.py", "review-local.py")
NOTIFIED = re.compile(r"<tool-use-id>([^<\\]+)</tool-use-id>")

@dataclass(frozen=True)
class Step:
    id: str
    text: str
    terminal: bool = False
    head: str = ""
    counted: bool = True
    anchor: str = ""
    report: dict | None = None
    poll: bool = False
    key: str = ""
    spec: dict | None = None


def agent_kind(agent: str) -> str:
    from agent_provider import hook_kind

    return hook_kind(agent)


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def common(root: Path) -> Path:
    return harness_root(root).parent


def harness_dir(root: Path, name: str) -> Path:
    folder = harness_root(root) / name
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def state_file(root: Path, session: str) -> Path:
    path = session_file(root, session)
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


NOTIFICATION = "<task-notification>"


def heard_file(root: Path, session: str) -> Path:
    return state_file(root, session).with_suffix(".entry")


def watch_file(root: Path, change: int) -> Path:
    return harness_dir(root, "watch") / f"{change}.json"


def read_json(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def live(root: Path, session: str) -> dict:
    state = read_json(state_file(root, session), {})
    return {} if state.get("done") else state


def closed(root: Path, session: str) -> dict:
    state = read_json(state_file(root, session), {})
    return state if state.get("done") else {}


def close(root: Path, state: dict) -> None:
    with locked(state_file(root, state["session"]).with_suffix(".lock")):
        current = read_json(state_file(root, state["session"]), {}) or state
        save(root, {**current, "done": now()})


def save(root: Path, state: dict) -> None:
    write_json(state_file(root, state["session"]), state)


def update(root: Path, session: str, change) -> dict:
    with locked(state_file(root, session).with_suffix(".lock")):
        state = live(root, session)
        if state:
            change(state)
            save(root, state)
        return state


def forget(root: Path, session: str) -> None:
    path = state_file(root, session)
    for item in path.parent.glob(path.stem + ".*"):
        item.unlink(missing_ok=True)


def pin(root: Path, state: dict, **fields) -> None:
    state.update(fields)
    update(root, state["session"], lambda fresh: fresh.update(fields))


def fresh_state(session: str, agent: str, transcript: str = "") -> dict:
    return {"session": session, "agent": agent, "since": now(), "acks": {}, "rounds": [],
            **({"transcript": transcript} if transcript else {})}


def engage(root: Path, session: str, agent: str, transcript: str = "") -> dict:
    state = live(root, session)
    if not state:
        state = fresh_state(session, agent)
        save(root, state)
    remember(root, state, transcript)
    return state


def remember(root: Path, state: dict, transcript: str) -> None:
    if transcript and state.get("transcript") != transcript:
        pin(root, state, transcript=transcript)


def background(transcript: str) -> bool:
    commands, launched, notified = set(), set(), set()
    since = time.time() - BACKGROUND_HOURS * 3600
    try:
        with open(transcript, encoding="utf-8", errors="replace") as handle:
            for line in handle:
                if "<task-notification>" in line:
                    notified.update(NOTIFIED.findall(line))
                call = '"tool_use"' in line and any(name in line for name in PIPELINE_COMMANDS)
                if not call and '"backgroundTaskId"' not in line and '"isAsync"' not in line:
                    continue
                try:
                    item = json.loads(line)
                    blocks = [block for block in item["message"]["content"] if isinstance(block, dict)]
                except (ValueError, KeyError, TypeError):
                    continue
                for block in blocks:
                    command = str((block.get("input") or {}).get("command", ""))
                    if block.get("type") == "tool_use" and any(name in command for name in PIPELINE_COMMANDS):
                        commands.add(block.get("id"))
                result = item.get("toolUseResult")
                if not isinstance(result, dict) or moment(str(item.get("timestamp", ""))) < since:
                    continue
                for use in filter(None, (block.get("tool_use_id") for block in blocks)):
                    if result.get("isAsync") is True:
                        launched.add(use)
                    elif result.get("backgroundTaskId") and use in commands:
                        launched.add(use)
    except OSError:
        return False
    return bool(launched - notified)


pipeline_of = engine.pipeline_of
state_pipeline = engine.state_pipeline


def pipeline_steps(state: dict) -> list[dict]:
    return [step for _, step in engine.pairs(engine.stages(state_pipeline(state)))]


def next_command(state: dict, pipeline: str = "") -> str:
    return NEXT.format(pipeline or state_pipeline(state), state["session"])


def launches(words: list[str]) -> bool:
    while words and (re.fullmatch(r"\w+=.*", words[0]) or re.search(r"(^|[/\\])(python[\d.]*|python\.cmd|py)$", words[0])
                     or words[0].startswith("-") and words[0] != "-"):
        words = words[1:]
    return (len(words) >= 3 and re.search(r"(^|[/\\])pipeline-run\.py$", words[0]) is not None
            and words[1] == "next" and words[2] in engine.entry_pipelines()
            and not any(word.split("=", 1)[0] in ("--report", "--delegate") for word in words))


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
    return {"SessionId": state["session"], "GateCommand": next_command(state)}


def terms(state: dict) -> str:
    context = Course(state)
    return facts_change.terms(context) if pipeline_facts.produced(context.step_list, "task-branch") else ""


def reported(state: dict, outcome: str) -> str:
    return engine.render(engine.session("report"), {**session_values(state), "PipelineState": outcome})


def bound(workspace: Workspace, state: dict) -> dict | None:
    branch = state.get("branch", "")
    if not branch:
        return None
    data = read_json(workspace.paths(branch)[0], {})
    if data.get("branch") != branch:
        return {"branch": branch, "change": state.get("change", 0), "phase": "retired", "path": ""}
    number = int(data.get("change") or 0)
    if number and state.get("change") != number:
        pin(workspace.root, state, change=number)
    return data


def spoken(root: Path, prompt: str) -> dict | None:
    called = skill_call(prompt, root)
    if not called:
        return None
    spec = engine.skills()[called.group("skill")]
    words = prompt[called.end():].split()
    entry = {} if spec["pipeline"] == pipeline_of({}) else {"pipeline": spec["pipeline"]}
    while words and words[0].startswith("--"):
        flag, value = words[0][2:], "".join(words[1:2])
        if flag not in spec["flags"] or not re.fullmatch(spec["flags"][flag], value):
            return {"error": " ".join(words[:2])}
        entry[flag] = value
        words = words[2:]
    return entry


def entry_module(pipeline: str) -> None:
    module = engine.entry_of(pipeline).get("module")
    if module and module not in module_paths():
        raise RuntimeError(msg("gate_entry_module", engine.skill_of(pipeline), module))


def enter(root: Path, state: dict) -> dict:
    path = heard_file(root, state["session"])
    claimed = path.with_name(f"{path.name}.{os.getpid()}")
    try:
        os.replace(path, claimed)
    except OSError:
        return state
    try:
        heard = read_json(claimed, None)
        if heard is None:
            return state
        if "error" in heard:
            raise RuntimeError(msg("gate_entry_flag", heard["error"]))
        if "base" in heard:
            heard["base"] = "origin/" + heard["base"].removeprefix("origin/")
        known = state.get("entry", {})
        entry_module(pipeline_of(heard))
        if known and pipeline_of(known) != pipeline_of(heard):
            leave = next_command(state, pipeline_of(known)) + " --leave"
            raise RuntimeError(msg("gate_entry_pipeline", engine.skill_of(pipeline_of(heard)), leave))
        entry = {**known, **heard}
        pin(root, state, heard=heard)
        if entry != known:
            if state.get("branch"):
                raise RuntimeError(msg("gate_entry_bound", state["branch"], next_command(state) + " --leave"))
            pin(root, state, entry=entry)
    except BaseException:
        with suppress(FileExistsError):
            os.link(claimed, path)
        raise
    finally:
        claimed.unlink(missing_ok=True)
    return state


def local_model(agent: str) -> str:
    from agent_provider import KINDS

    return KINDS.get(agent, {}).get("model") or msg("gate_session_model")


def entry_base(root: Path, session: str, base: str, branch: str) -> str:
    state = live(root, session)
    state = enter(root, state) if state else state
    wanted = state.get("entry", {}).get("base", "") if state.get("branch", branch) == branch else ""
    if base and wanted and base != wanted:
        raise RuntimeError(msg("gate_entry_base", wanted, base))
    return base or wanted


def attach(root: Path, session: str, data: dict) -> None:
    state = live(root, session)
    if not state:
        raise RuntimeError(msg("gate_session_unknown", session))
    if state.get("branch", data["branch"]) != data["branch"]:
        heard = state.get("heard", {})
        state = {**fresh_state(session, state["agent"], state.get("transcript", "")), "entry": dict(heard), "heard": heard}
    state.update(branch=data["branch"], change=data.get("change", 0))
    facts_review.default_checks(state, data)
    if pipeline_facts.produced(pipeline_steps(state), "reviewed"):
        facts_review.default_review(state, data)
    save(root, state)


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


def watching(root: Path, change: int) -> bool:
    beat = read_json(watch_file(root, change), {}).get("beat", "")
    return bool(beat) and time.time() - moment(beat) < 3 * WATCH_SECONDS


def report(flow: "Session", pull, known: bool | None, outcome: str) -> dict:
    state = flow.state
    found = {"PipelineState": outcome, "EntryTerms": terms(state),
             "ChangeLink": forge.change_link(pull.number) if pull else str(state.get("change") or "-"),
             "ReviewVerdicts": msg("value_unavailable"), "Assumptions": msg("value_no")}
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
        raise RuntimeError(msg("gate_report_none", state["session"]))
    text = text_templates.render("report/session", {**step.report, "SessionSummary": text_data.inert(text.strip()),
                                                    **session_cost.cost(change_cost.transcript(state))})
    if step.anchor:
        close(root, state)
    return text


def key_of(step: Step) -> str:
    return step.id + ":" + (step.head or digest(step.anchor or step.text)[:16])


def stalled(state: dict, step: Step) -> bool:
    stall = state.get("stall", {})
    return stall.get("key") == key_of(step) and stall.get("count", 0) >= STALL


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

    VALUES = ("SessionId", "GateCommand", "StepKey", "StepDoc")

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

    def state_path(self, suffix: str) -> Path:
        return state_file(self.root, self.state["session"]).with_suffix(suffix)

    def agent_kind(self) -> str:
        return agent_kind(self.state["agent"])

    def local_model(self) -> str:
        return local_model(self.agent_kind())

    def watching(self, change: int) -> bool:
        return watching(self.root, change)

    def remembered(self, name: str, default=None):
        return self.state.get("facts", {}).get(name, default)

    def keep(self, **fields) -> None:
        pin(self.root, self.state, facts={**self.state.get("facts", {}), **fields})

    def restart(self) -> None:
        def clear(fresh: dict) -> None:
            fresh.pop("facts", None)
            fresh["acks"] = {}

        update(self.root, self.state["session"], clear)
        clear(self.state)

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
        if outcome.kind == "end":
            return self.final(outcome.verdict, outcome.reason, head=head)
        spec = engine.variant(step, outcome.variant)
        text = engine.render(spec, {**self.values(step), **outcome.values})
        waiting = outcome.kind == "wait"
        return Step(spec.get("id", step["id"]), text + ("\n" + outcome.tail if outcome.tail else ""),
                    terminal=outcome.kind == "pause", head=head,
                    counted=(not waiting) if outcome.counted is None else outcome.counted,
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
            epoch = len({item["head"] for item in self.state["rounds"] if item["head"] != self.head})
            if (ack.get("epoch") == epoch) if step.get("scope") == "round" else (ack.get("head") == self.head):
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
        return git("rev-list", "--count", self.data["base"] + "..HEAD", cwd=self.path) != "0"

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
            print(msg("cost_journal_missing", self.state["session"]), file=sys.stderr)
            return
        try:
            write()
        except (forge.ForgeError, OSError, ValueError) as error:
            print(msg("gate_cost_unwritten", error), file=sys.stderr)
            return
        self.state = update(self.root, self.state["session"], lambda fresh: fresh.update({flag: key})) or self.state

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
        if paths and all(path.resolve().is_relative_to(workspace.reviews) for path in paths):
            return ""
        data = bound(workspace, state)
        folder = Path(data["path"]).resolve() if data and data["path"] else None
        folders = [workspace.common.parent] + ([folder] if folder else [])
        if paths and not any(path.resolve().is_relative_to(place) for path in paths for place in folders):
            return ""
        flow = cls(root, state, workspace, data)
        if data and not data["path"]:
            return ""
        for stage, step in flow.steps:
            if not step.get("guard"):
                continue
            found = flow.outcome(stage, step)
            if found is None:
                continue
            if not (found.edits and paths and all(path.resolve().is_relative_to(folder / found.edits) for path in paths)):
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
            outcome = run_command(step, data, self.state_path(f".{args.run}.log"), green,
                                  state.get("entry", {}).get("checks") == "local")
            changes.append(lambda fresh: fresh["acks"].update(
                {name: {"head": head, **outcome, "green": head if outcome["ok"] and clean else green}}))

        def change(fresh: dict) -> None:
            if args.done:
                stage, step = offer.acks[args.done]
                fresh["acks"][engine.key(stage, step)] = {
                    "head": head, "epoch": len({item["head"] for item in fresh["rounds"] if item["head"] != head})}
            for item in changes:
                if item:
                    item(fresh)

        return update(root, state["session"], change)


class MainSession(Session):

    @classmethod
    def guard(cls, root: Path, state: dict, paths: list[Path]) -> str:
        main = Workspace(root).common.parent.resolve()
        inside = [path for path in paths if path.resolve().is_relative_to(main)]
        return msg("gate_main_edit") if inside else ""

    def act(self, args: argparse.Namespace) -> dict:
        self.offer.validate(self.pipeline, args)
        flagged = self.flagged(args)
        if args.done or args.run or flagged:
            self.marked(args, flagged)
        return live(self.root, self.state["session"])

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
            update(self.root, self.state["session"], lambda fresh: fresh["acks"].update({step.key: {"head": step.head}}))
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
            step = replace(step, report=report(flow, pull, known, msg("gate_stall", step.id, STALL)))
        return step
    except forge.ForgeError as error:
        return Step("forge", msg("gate_forge_paused", error), terminal=True, head=flow.head, counted=False)


def before_edit(root: Path, state: dict, paths: list[Path]) -> str:
    return session_kind(state).guard(root, state, paths)


def delegation(state: dict) -> str:
    doc = engine.entry_of(state_pipeline(state)).get("delegate")
    if not doc:
        return ""
    return engine.render(engine.session("delegate"), {**session_values(state), "DelegateDoc": doc})


def on_prompt(root: Path, session: str, transcript: str = "", prompt: str = "", mode: str = "") -> str:
    human = not prompt.lstrip().startswith(NOTIFICATION)
    entry = spoken(root, prompt)
    ended = closed(root, session)
    if ended and human:
        if entry and "error" in entry:
            return msg("gate_entry_flag", entry["error"])
        kept = entry is None or not entry and pipeline_of(ended.get("entry", {})) == pipeline_of({})
        called = {} if kept else {"entry": entry, "defaulted": []}
        renewed = {**ended, **called, "mode": mode}
        save(root, renewed)
        return delegation(renewed)
    if entry is not None:
        write_json(heard_file(root, session), entry)

    def heard(state: dict) -> None:
        if human:
            state.pop("stall", None)
            if pipeline_facts.produced(pipeline_steps(state), "clarified"):
                facts_change.answered(state)
        if transcript:
            state["transcript"] = transcript

    if live(root, session):
        update(root, session, heard)
    return ""


def after_close(root: Path, session: str, starting: bool, paths: list[Path]) -> str:
    state = closed(root, session)
    if not state:
        return ""
    if starting:
        return delegation(state)
    places = [Path(item["worktree"]).resolve() for item in Workspace(root).worktrees() if item.get("worktree")]
    inside = [path for path in paths if any(path.resolve().is_relative_to(place) for place in places)]
    return delegation(state) if inside else ""


def inherited(state: dict) -> str:
    entry = {flag: value for flag, value in state.get("entry", {}).items() if flag not in state.get("defaulted", [])}
    skill = engine.skill_of(pipeline_of(entry))
    flags = [f"--{flag} {str(entry[flag]).removeprefix('origin/') if flag == 'base' else entry[flag]}"
             for flag in engine.skills()[skill]["flags"] if flag in entry]
    from agent_provider import KINDS

    return " ".join([KINDS[agent_kind(state.get("agent", ""))]["skillPrefix"] + skill, *flags])


UNATTENDED = ("auto", "bypassPermissions", "dontAsk")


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


def learned(log: Path, key: str) -> str:
    try:
        lines = log.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return ""
    for line in lines:
        with suppress(ValueError, AttributeError):
            found = json.loads(line).get(key)
            if found:
                return str(found)
    return ""


def delegate(root: Path, session: str, path: str, resume: bool = False) -> int:
    import uuid
    from agent_provider import KINDS
    from executables import command

    state = closed(root, session)
    if not state:
        raise RuntimeError(msg("gate_delegate_open", session))
    try:
        body = Path(path).read_text(encoding="utf-8").strip()
    except OSError as error:
        raise RuntimeError(msg("gate_delegate_unread", path, error.strerror or error)) from None
    if not body or body.split()[0].startswith("--"):
        raise RuntimeError(msg("gate_delegate_body", path))
    kind = KINDS[agent_kind(state.get("agent", ""))]
    spec, executor, binary = kind["delegate"], state.get("executor", {}), command(kind["binary"])
    if alive(executor.get("pid", 0)):
        raise RuntimeError(msg("gate_delegate_busy", executor["pid"], executor.get("log", "-")))
    allowed = UNATTENDED if spec.get("mode") else ("bypassPermissions",)
    if state.get("mode") not in allowed:
        raise RuntimeError(msg("gate_delegate_mode", state.get("mode") or "-", ", ".join(allowed)))
    ident = executor.get("id") or (learned(Path(executor["log"]), spec["learn"]) if spec.get("learn") and executor else "")
    if resume and not ident:
        raise RuntimeError(msg("gate_delegate_unlearned", executor["log"]) if executor else msg("gate_delegate_resume"))
    if not resume:
        ident = "" if spec.get("learn") else str(uuid.uuid4())
        if spec.get("create"):
            made = subprocess.run([*binary, *spec["create"]], cwd=root, capture_output=True, text=True, errors="replace", check=False)
            ident = made.stdout.strip().splitlines()[-1] if made.returncode == 0 and made.stdout.strip() else ""
            if not ident:
                raise RuntimeError(msg("gate_delegate_chat", kind["binary"], (made.stderr or made.stdout).strip()[-300:]))
    flags = [part.replace("{id}", ident) for part in spec["resume" if resume else "start"]]
    mode = [spec["mode"], state["mode"]] if spec.get("mode") else []
    text = body if resume else inherited(state) + "\n\n" + body
    log = Path(executor["log"]) if resume else harness_dir(root, "delegate") / f"{ident or uuid.uuid4()}.log"
    with log.open("a", encoding="utf-8") as output:
        detached = {"start_new_session": True} if os.name != "nt" else {
            "creationflags": subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP}
        child = subprocess.Popen([*binary, *flags, text, *mode], cwd=root, stdout=output, stderr=subprocess.STDOUT,
                                 **detached)
    pin_closed(root, state, executor={"id": ident, "pid": child.pid, "log": str(log)})
    print(msg("gate_delegate_started", child.pid, log), flush=True)
    code = child.wait()
    print(log.read_text(encoding="utf-8", errors="replace")[-4000:])
    return code


def pin_closed(root: Path, state: dict, **fields) -> None:
    with locked(state_file(root, state["session"]).with_suffix(".lock")):
        save(root, {**(read_json(state_file(root, state["session"]), {}) or state), **fields})


def on_stop(root: Path, state: dict, transcript: str = "") -> str:
    remember(root, state, transcript)
    if background(transcript or change_cost.transcript(state)):
        return ""
    step = evaluate(root, state)
    key = key_of(step)
    if step.terminal and step.id == "done" and state.get("reported") == key:
        close(root, state)
        return ""
    reply = []

    def change(fresh: dict) -> None:
        if step.terminal:
            reply.append("" if fresh.get("reported") == key else step.text)
            fresh["reported"] = key
            return
        stall = fresh.get("stall", {})
        count = stall.get("count", 0) + 1 if stall.get("key") == key and step.counted else 1
        fresh["stall"] = {"key": key, "count": count}
        told = "\n\n" + reported(fresh, msg("gate_stall", step.id, STALL)) if count == STALL else ""
        reply.append("" if count > STALL else step.text + told)

    update(root, state["session"], change)
    return reply[0] if reply else ""


def resolve(root: Path, session: str) -> dict:
    if session:
        state = live(root, session)
        if not state:
            raise RuntimeError(msg("gate_session_unknown", session))
        return state
    if os.environ.get("HARNESS_AGENT_RUN"):
        raise RuntimeError(msg("gate_agent_run"))
    states = [state for state in (read_json(path, {}) for path in sessions_dir(root).glob("*.json"))
              if state.get("session") and not state.get("done")]
    branch = git("branch", "--show-current", cwd=root)
    found = [state for state in states if branch and state.get("branch") == branch
             or time.time() - moment(state.get("since", "")) < 120]
    if not found:
        raise RuntimeError(msg("gate_session_required"))
    return max(found, key=lambda state: state["since"])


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
    tail = log_tail(log, 15).rstrip()
    print(tail)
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
        if args.done and args.done not in self.names():
            raise RuntimeError(msg("gate_step_unknown", args.done, ", ".join(sorted(self.names()))))
        if args.run and args.run not in self.run_names():
            raise RuntimeError(msg("gate_step_unknown", args.run, ", ".join(self.run_names())))


def owned(step: Step, run: str) -> dict:
    if not step.spec or step.spec.get("run") != run:
        raise RuntimeError(msg("gate_owned_early", run) + "\n" + step.text)
    return step.spec


def cli(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="pipeline-run.py next", description=msg("gate_cli"))
    parser.add_argument("pipeline", choices=engine.entry_pipelines())
    parser.add_argument("--session", default="")
    parser.add_argument("--done", default="")
    parser.add_argument("--run", default="", metavar="STEP")
    for found in pipeline_facts.actions().values():
        for flag, options in found.flags:
            parser.add_argument("--" + flag, **options)
    parser.add_argument("--wait", action="store_true")
    parser.add_argument("--background", action="store_true")
    parser.add_argument("--leave", action="store_true")
    parser.add_argument("--report", type=argparse.FileType("r", encoding="utf-8"), metavar="FILE")
    parser.add_argument("--delegate", default="", metavar="FILE")
    parser.add_argument("--resume", action="store_true")
    args = parser.parse_args(argv)
    root = Path(git("rev-parse", "--show-toplevel", cwd=Path.cwd()))
    try:
        if args.delegate:
            return delegate(root, args.session, args.delegate, args.resume)
        state = resolve(root, args.session)
        if args.report:
            print(summary(root, state, args.report.read()))
            return 0
        if args.leave:
            forget(root, state["session"])
            return 0
        state = enter(root, state)
        if args.pipeline != state_pipeline(state) and args.pipeline != pipeline_of({}):
            entry_module(args.pipeline)
            if state.get("branch"):
                raise RuntimeError(msg("gate_entry_bound", state["branch"], next_command(state) + " --leave"))
            pin(root, state, entry={**state.get("entry", {}), "pipeline": args.pipeline})
        state = session_for(root, state).act(args)
        print(waited(root, state, args).text)
        return 0
    except (RuntimeError, OSError, ValueError, KeyError, forge.ForgeError) as error:
        print(msg("gate_failed", error), file=sys.stderr)
        return 1


def await_merge(root: Path, change: int, detach: bool) -> int:
    main = common(root).parent
    if watching(root, change):
        print(msg("gate_watch_running", change))
        return 0
    if detach:
        flags = {"start_new_session": True} if os.name != "nt" else {
            "creationflags": subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP}
        log = watch_file(root, change).with_suffix(".log")
        with log.open("a", encoding="utf-8") as handle:
            subprocess.Popen([sys.executable, str(Path(__file__).parent / "pipeline" / "task-worktree.py"), "await-merge",
                              "--change", str(change), "--root", str(main)],
                             cwd=main, stdin=subprocess.DEVNULL, stdout=handle, stderr=handle, **flags)
        print(msg("gate_watch_started", change, log))
        return 0
    beat = watch_file(root, change)
    stop = time.time() + WATCH_DAYS * 86400
    try:
        while time.time() < stop:
            write_json(beat, {"pid": os.getpid(), "beat": now()})
            try:
                pull = forge.change(change)
            except forge.ForgeError as error:
                print(msg("gate_watch_retry", WATCH_SECONDS // 60, error), file=sys.stderr, flush=True)
                pull = None
            if pull and pull.state in ("merged", "closed"):
                if pull.state == "merged":
                    print(Workspace(main).cleanup(change), flush=True)
                return 0
            time.sleep(WATCH_SECONDS)
        return 1
    finally:
        beat.unlink(missing_ok=True)
