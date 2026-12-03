from __future__ import annotations

import argparse
from contextlib import suppress
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from functools import cache, cached_property
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys
import time

from agent_hook import harness_root, session_file, sessions_dir, skill_call
from ci_common import (BASE_BRANCH, CUT_PREFIX, READY_STATUS, agent_context, change_env, check_context, checks_state,
                       ci_checked, failing, forge, head_checks, log_tail, moment, msg, opened_into, protected_status,
                       release_branches, threads_resolved)
from executables import executable
from manifest import module_on, module_paths
import pipeline_engine as engine
import pipeline_facts
from pipeline_state import Blocked, base_manifest, digest, locked, write_json
from process_config import fallback
import change_cost
import session_cost
import text_data
import text_templates
from task_workspace import Workspace, dirty, git

NEXT = "./.harness/hooks/python.cmd .harness/kit/scripts/pipeline/pipeline-run.py next {} --session {}"
WATCH_SECONDS = 300
WATCH_DAYS = 14
WAIT_SECONDS = 100
STALL = 3
RELEASE_START_MINUTES = 180
BACKGROUND_HOURS = 2
PIPELINE_COMMANDS = ("pipeline-run.py", "review-local.py")
NOTIFIED = re.compile(r"<tool-use-id>([^<\\]+)</tool-use-id>")
INTERACTIVE_FLAGS = ("question", "assume", "clarified", "sdd")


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
    return {"claude": "claude-code"}.get(agent, agent)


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
    return {"session": session, "agent": agent, "since": now(), "acks": {}, "rounds": [], "clarify": {},
            "assumptions": [], **({"transcript": transcript} if transcript else {})}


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


def pipeline_of(entry: dict) -> str:
    return entry.get("pipeline") or engine.skills()[engine.default_skill()]["pipeline"]


def state_pipeline(state: dict) -> str:
    return pipeline_of(state.get("entry", {}))


def spec_of(state: dict) -> dict:
    return engine.entry_of(state_pipeline(state))


def releasing(state: dict) -> bool:
    return spec_of(state).get("workspace") == "main"


def pipeline_skill(pipeline: str) -> str:
    return engine.skill_of(pipeline)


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


def step_values(state: dict, key: str, head: str = "", **extra) -> dict:
    return {**session_values(state), "StepKey": key, "Head": head[:9], **extra}


def terms(state: dict) -> str:
    entry = state.get("entry", {})
    base = entry.get("base") or BASE_BRANCH
    return msg("gate_entry", base.removeprefix("origin/"), entry.get("review") or review_default(base),
               entry.get("rounds") or round_limit(state) or "max", entry.get("merge") or "human")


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
        raise RuntimeError(msg("gate_entry_module", pipeline_skill(pipeline), module))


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
            raise RuntimeError(msg("gate_entry_pipeline", pipeline_skill(pipeline_of(heard)), leave))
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


@cache
def review_default(base: str) -> str:
    try:
        project = base_manifest(base, "project/manifest.json")
    except Blocked:
        project = {}
    if project and not module_on(project.get("modules", {}).get("review")):
        return "local"
    return project.get("modules", {}).get("agents", {}).get("settings", {}).get("review", "local")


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
    entry = state.setdefault("entry", {})
    if "review" not in entry:
        entry["review"] = review_default(data["base"])
        state["defaulted"] = ["review"]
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


def round_limit(state: dict) -> int | None:
    rounds = state.get("entry", {}).get("rounds", "")
    if rounds:
        return None if rounds == "max" else int(rounds)
    return engine.transition(state_pipeline(state)).get("limit")


def unreviewed(state: dict) -> bool:
    return round_limit(state) == 0


def report(state: dict, pull, current: dict | None, outcome: str) -> dict:
    if current is None:
        lines = msg("value_unavailable")
    else:
        lines = ", ".join(f"{name}: {item['state']} ({item['source']}, {item['sha'][:9]})"
                          for name, item in sorted(current.items())) or msg("value_no")
    return {"PipelineState": outcome, "EntryTerms": "" if releasing(state) else terms(state),
            "ChangeLink": forge.change_link(pull.number) if pull else str(state.get("change") or "-"),
            "ReviewVerdicts": lines,
            "Assumptions": "\n".join("- " + item for item in state["assumptions"]) or msg("value_no")}


def final(kind: str, state: dict, pull, current: dict | None, outcome: str, **fields) -> Step:
    return Step(kind, reported(state, outcome), terminal=True, anchor=outcome,
                report=report(state, pull, current, outcome), **fields)


def summary(root: Path, state: dict, text: str) -> str:
    if not text.strip():
        raise RuntimeError(msg("gate_report_empty"))
    step = evaluate(root, state, reporting=True)
    if step.report is None:
        raise RuntimeError(msg("gate_report_none", state["session"]))
    text = text_templates.render("report/session", {**step.report, "SessionSummary": text_data.inert(text.strip()),
                                                    **session_cost.cost(change_cost.transcript(state))})
    close(root, state)
    return text


def key_of(step: Step) -> str:
    return step.id + ":" + (step.head or digest(step.anchor or step.text)[:16])


def stalled(state: dict, step: Step) -> bool:
    stall = state.get("stall", {})
    return stall.get("key") == key_of(step) and stall.get("count", 0) >= STALL


class Session:

    VALUES = ("SessionId", "GateCommand", "StepKey", "Head", "StepDoc", "WorkTree")

    def __init__(self, root: Path, state: dict):
        self.root, self.state = root, state
        self.pipeline = state_pipeline(state)
        self.stages = engine.stages(self.pipeline)
        self.steps = engine.pairs(self.stages)

    head = ""
    path = None
    pull = None
    current: dict | None = None

    @property
    def subject(self):
        return self.pull

    def ack(self, stage: dict, step: dict) -> dict:
        return self.state["acks"].get(engine.key(stage, step), {})

    def values(self, step: dict, **extra) -> dict:
        return step_values(self.state, step["id"], self.head, StepDoc=step.get("doc", ""), WorkTree=self.path, **extra)

    def final(self, kind: str, outcome: str, **fields) -> Step:
        return final(kind, self.state, self.pull, self.current, outcome, **fields)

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
        return self.human(stage, step)

    def human(self, stage: dict, step: dict) -> pipeline_facts.Outcome | None:
        raise NotImplementedError

    @classmethod
    def executor_variants(cls, step: dict, steps: list[dict]) -> dict[str, tuple[str, ...]]:
        if step["executor"] == "agent":
            return {"ack": ()}
        if step["executor"] == "script":
            return {"command": ()} if step.get("command") else {}
        return cls.human_variants(step, steps)

    @classmethod
    def human_variants(cls, step: dict, steps: list[dict]) -> dict[str, tuple[str, ...]]:
        raise NotImplementedError

    def walk(self, found: list[tuple[dict, dict]]) -> Step | None:
        return engine.walk(found, self.evaluate)

    def report_parts(self) -> tuple:
        return self.pull, self.current


class TaskSession(Session):

    def __init__(self, root: Path, state: dict, workspace: Workspace, data: dict | None):
        super().__init__(root, state)
        self.workspace, self.data = workspace, data
        self.path = Path(data["path"]) if data else None

    @cached_property
    def head(self) -> str:
        return git(self.path, "rev-parse", "HEAD") if self.path else ""

    @cached_property
    def dirty(self) -> bool:
        return dirty(self.path)

    @cached_property
    def committed(self) -> bool:
        return git(self.path, "rev-list", "--count", self.data["base"] + "..HEAD") != "0"

    @cached_property
    def pull(self):
        return change_of(self.workspace, self.data, self.state)

    @cached_property
    def history(self) -> tuple[dict, set[str], list[tuple[str, str, str]]]:
        from facts_review import verdicts

        return verdicts(self.pull) if self.pull else ({}, set(), [])

    @cached_property
    def current(self) -> dict:
        return self.history[0]

    @cached_property
    def returned(self) -> set[str]:
        return self.history[1]

    @cached_property
    def pending(self) -> list[dict]:
        from facts_review import pending_passes

        return pending_passes(self.pull, self.current, self.history[2]) if self.pull and not unreviewed(self.state) else []

    @cached_property
    def labels(self) -> set[str]:
        return {step["handoff"]["label"] for _, step in self.steps if step.get("handoff", {}).get("label")}

    @classmethod
    def human_variants(cls, step: dict, steps: list[dict]) -> dict[str, tuple[str, ...]]:
        found = {"handoff": ("MergeLabel", "ChangeNumber")} if any(item.get("handoff") for item in steps) else {}
        if step.get("handoff"):
            found["merge"] = ("MergeLabel", "MergeMethod", "ChangeNumber", "MergeHead")
        return {**found, "watch": ("ChangeNumber",)}

    def merge_label(self) -> str:
        return next(iter(sorted(self.labels)), "")

    def human(self, stage: dict, step: dict) -> pipeline_facts.Outcome | None:
        label = self.merge_label()
        handed = self.state["acks"].get("handoff", {}).get("head")
        if (label and self.state.get("entry", {}).get("merge") == "agent" and not self.pull.draft
                and not handed == self.pull.head_sha == self.head):
            return pipeline_facts.act("handoff", {"MergeLabel": label, "ChangeNumber": self.pull.number})
        if self.labels & set(self.pull.labels):
            handoff = step.get("handoff", {})
            return pipeline_facts.act("merge", {
                "MergeLabel": handoff["label"], "MergeMethod": step.get("method", ""),
                "ChangeNumber": self.pull.number, "MergeHead": self.pull.head_sha}) if handoff.get("label") else None
        if watching(self.root, self.pull.number):
            return pipeline_facts.end(step["id"], msg("gate_outcome_waiting"))
        return pipeline_facts.act("watch", {"ChangeNumber": self.pull.number})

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

    def settled(self) -> Step | None:
        for index, (stage, step) in enumerate(self.steps):
            for fact in pipeline_facts.facts(step):
                if not fact.settle:
                    continue
                found = fact.settle(self)
                if isinstance(found, pipeline_facts.Outcome):
                    return self.answer(stage, step, found)
                if found:
                    return self.walk(self.steps[index + 1:])
        return None

    def next(self) -> Step:
        if self.data:
            for _, step in self.steps:
                for fact in pipeline_facts.facts(step):
                    if fact.prepare:
                        fact.prepare(self)
        found = self.walk(self.steps)
        if found:
            return self.settled() or found
        return final("done", self.state, self.pull, self.current, msg("gate_outcome_done"))


class MainSession(Session):

    VALUES = ("SessionId", "GateCommand", "ProductionBranch", "BaseBranch", "ChangeNumber", "ChangeLink", "FixRef",
              "PollMinutes")

    def __init__(self, root: Path, state: dict):
        super().__init__(root, state)
        self.branch, self.base = release_branches()
        self.found: dict[str, dict] = {}
        self.detouring = False

    def remembered(self, name: str, default=None):
        return self.state.get("facts", {}).get(name, default)

    def keep(self, **fields) -> None:
        pin(self.root, self.state, facts={**self.state.get("facts", {}), **fields})

    @cached_property
    def pull(self):
        number = self.remembered("release", 0)
        if number:
            return forge.change(number)
        found = opened_into(self.branch, CUT_PREFIX)
        if found:
            self.keep(release=found[0].number)
        return found[0] if found else None

    @property
    def detour(self) -> dict:
        return self.state.get("detour") or {}

    @cached_property
    def fix(self):
        return forge.change(self.detour["change"]) if self.detour else None

    @property
    def subject(self):
        return self.fix if self.detouring else self.pull

    def values(self, step: dict, **extra) -> dict:
        pull, fix = self.pull, self.fix
        return {**session_values(self.state), "ProductionBranch": self.branch, "BaseBranch": self.base,
                "ChangeNumber": pull.number if pull else "", "ChangeLink": forge.change_link(pull.number) if pull else "",
                "FixRef": forge.change_ref(fix.number) if fix else "", "PollMinutes": fallback("pollMinutes"),
                **extra}

    def checks(self, sha: str, merged: bool) -> dict:
        if sha not in self.found:
            self.found[sha] = {check.name: check for check in forge.checks(sha)} if merged else head_checks(sha)
        return self.found[sha]

    @staticmethod
    def failed(checks: dict) -> str:
        return ", ".join(f"{check.name} ({check.url})" if check.url else check.name for check in failing(checks, skipped))

    @classmethod
    def human_variants(cls, step: dict, steps: list[dict]) -> dict[str, tuple[str, ...]]:
        return {"merge": (), "wait": ("ReleaseState",)}

    def target(self, into: str) -> str:
        return self.branch if into == "production" else self.base

    def human(self, stage: dict, step: dict) -> pipeline_facts.Outcome | None:
        pull = self.subject
        checks = self.checks(pull.head_sha, False)
        ready = not pull.draft and not checks_state(checks, skipped) and green(checks)
        if ready and self.state.get("entry", {}).get("merge") == "agent":
            return pipeline_facts.act("merge", head=pull.head_sha)
        waited = msg("gate_release_fix", forge.change_ref(pull.number)) if self.detouring else msg("gate_release_merge")
        return pipeline_facts.wait("wait", {"ReleaseState": waited}, head=pull.head_sha)

    def restart(self) -> None:
        def clear(fresh: dict) -> None:
            for name in ("facts", "detour"):
                fresh.pop(name, None)
            fresh["acks"] = {}

        update(self.root, self.state["session"], clear)
        clear(self.state)

    def next(self) -> Step:
        detour = self.detour
        if detour and not (detour.get("abandon") and self.pull is not None and self.pull.state == "merged"):
            self.detouring = True
            found = self.walk(engine.pairs(engine.stages(detour["pipeline"])))
            self.detouring = False
            if found:
                return found
            if detour["resume"] == "restart":
                head = self.fix.merge_sha
                self.restart()
                found = MainSession(self.root, self.state).next()
                return found if found.head else replace(found, head=head)
        found = self.walk(self.steps)
        return found or final("done", self.state, self.pull, None, msg("gate_outcome_done"))

    def report_parts(self) -> tuple:
        return self.pull, None


def skipped(name: str) -> bool:
    return name == agent_context() or protected_status(name)


def green(found: dict) -> bool:
    return not ci_checked() or getattr(found.get(check_context()), "kind", "") == "job"


SESSIONS = {"task": TaskSession, "main": MainSession}


def session_for(root: Path, state: dict, workspace: Workspace | None = None) -> Session:
    if releasing(state):
        return MainSession(root, state)
    workspace = workspace or Workspace(root)
    return TaskSession(root, state, workspace, bound(workspace, state))


def waited(root: Path, state: dict, args: argparse.Namespace) -> Step:
    wait = fallback("waitMinutes") * 60 if args.background else WAIT_SECONDS
    deadline, poll = time.time() + wait, min(fallback("pollMinutes") * 60, wait / 4)
    step = evaluate(root, state)
    while args.wait and step.poll and time.time() < deadline:
        time.sleep(max(1.0, min(poll, deadline - time.time())))
        step = evaluate(root, state)
    return step


def evaluate(root: Path, state: dict, reporting: bool = False) -> Step:
    flow = session_for(root, state)
    if isinstance(flow, TaskSession):
        data = flow.data
        if data and (data.get("phase") == "retired" or not data["path"] or not Path(data["path"]).is_dir()):
            if not reporting:
                return final("done", state, None, {}, msg("gate_outcome_done"))
            try:
                return flow.final("done", msg("gate_outcome_done"))
            except forge.ForgeError:
                return final("done", state, None, None, msg("gate_outcome_done"))
    try:
        step = flow.next()
        if reporting and step.report is None and stalled(state, step):
            pull, current = flow.report_parts() if isinstance(flow, MainSession) or flow.data else (None, {})
            step = replace(step, report=report(state, pull, current, msg("gate_stall", step.id, STALL)))
        return step
    except forge.ForgeError as error:
        return final("blocked", state, None, None, msg("gate_blocked", error), head=flow.head)


def before_edit(root: Path, state: dict, paths: list[Path]) -> str:
    if releasing(state):
        main = Workspace(root).common.parent.resolve()
        inside = [path for path in paths if path.resolve().is_relative_to(main)]
        return msg("gate_release_edit") if inside else ""
    workspace = Workspace(root)
    if paths and all(path.resolve().is_relative_to(workspace.reviews) for path in paths):
        return ""
    data = bound(workspace, state)
    folder = Path(data["path"]).resolve() if data and data["path"] else None
    folders = [workspace.common.parent] + ([folder] if folder else [])
    if paths and not any(path.resolve().is_relative_to(place) for path in paths for place in folders):
        return ""
    flow = TaskSession(root, state, workspace, data)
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
        return engine.render(engine.session("wrongCopy"), {"WorkTree": data["path"]})
    return ""


def delegation(state: dict) -> str:
    doc = next(entry["delegate"] for entry in engine.entries().values() if entry.get("delegate"))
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
            if state.get("clarify", {}).get("questions"):
                state["clarify"]["answered"] = True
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
    skill = pipeline_skill(pipeline_of(entry))
    flags = [f"--{flag} {str(entry[flag]).removeprefix('origin/') if flag == 'base' else entry[flag]}"
             for flag in engine.skills()[skill]["flags"] if flag in entry]
    return " ".join([("$" if agent_kind(state.get("agent", "")) == "codex" else "/") + skill, *flags])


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
            made = subprocess.run([*binary, *spec["create"]], cwd=root, capture_output=True, text=True, check=False)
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
    states = [read_json(path, {}) for path in sessions_dir(root).glob("*.json")]
    fresh = [state for state in states if state.get("session") and not state.get("done")
             and time.time() - moment(state.get("since", "")) < 120]
    if not fresh:
        raise RuntimeError(msg("gate_session_required"))
    return max(fresh, key=lambda state: state["since"])


def run_command(step: dict, data: dict, log: Path, green: str = "") -> dict:
    command = [executable(part) if part == "python3" else part for part in step["command"]]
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


def confirmed(pull, head: str, local: bool) -> None:
    if pull.head_sha != head:
        raise RuntimeError(msg("gate_owned_stale"))
    if not threads_resolved(pull.number):
        raise RuntimeError(msg("runtime_review_threads_are_unreadable_or_unresolved"))
    checks = head_checks(head)
    check = checks.get(check_context())
    if ci_checked() and getattr(check, "state", "") != "success":
        raise RuntimeError(msg("runtime_missing_or_unsuccessful_required_check") + check_context())
    if ci_checked() and getattr(check, "kind", "") != "job":
        raise RuntimeError(msg("runtime_required_ci_job_is_missing_a_same_name_status_is_insufficient") + check_context())
    if checks_state(checks, lambda name: name == agent_context() or local and protected_status(name)):
        raise RuntimeError(msg("runtime_a_pr_check_is_pending_or_failed"))
    ready = checks.get(READY_STATUS)
    if not local and (getattr(ready, "state", "") != "success" or getattr(ready, "kind", "") != "status"):
        raise RuntimeError(msg("runtime_current_protected_process_readiness_does_not_match_the_review_rou"))


def mark_ready(number: int, head: str) -> None:
    forge.mark_ready(number)
    seen = forge.change(number)
    if seen is None or seen.head_sha != head:
        raise RuntimeError(msg("gate_ready_stale", number))
    if seen.draft:
        raise RuntimeError(msg("gate_ready_kept"))


@dataclass(frozen=True)
class Offer:

    acks: dict[str, tuple[dict, dict]]
    marks: dict[str, list[str]]
    runs: dict[str, list[dict]]
    commands: dict[str, tuple[dict, dict]]
    detours: list[str]
    interactive: bool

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
        detours = []
        for stage, step, _, spec in engine.declared(pipeline):
            if spec.get("done"):
                marks.setdefault(spec["done"], []).append(spec.get("id", step["id"]))
            if spec.get("run"):
                runs.setdefault(spec["run"], []).append(spec)
            if spec.get("detour"):
                detours.append(spec.get("id", step["id"]))
        if any(step.get("handoff") for _, step in engine.pairs(engine.stages(pipeline))):
            spec = engine.session("handoff")
            runs.setdefault(spec["run"], []).append(spec)
        interactive = any(step.get("interactive") for _, step in engine.pairs(engine.stages(pipeline)))
        return cls(acks, marks, runs, commands, detours, interactive)

    def names(self) -> list[str]:
        return [*self.acks, *self.marks]

    def run_names(self) -> list[str]:
        return [*self.runs, *self.commands]

    def free(self, run: str) -> bool:
        actions = pipeline_facts.actions()
        return run in self.commands or all(not actions[spec.get("action", run)].owned for spec in self.runs.get(run, []))


def act_flags(args: argparse.Namespace) -> list[str]:
    return [f"--{flag}" for flag in INTERACTIVE_FLAGS if getattr(args, flag)]


def validate(offer: Offer, pipeline: str, args: argparse.Namespace) -> None:
    foreign = act_flags(args) if not offer.interactive else []
    if args.local and "review-round" not in {spec.get("action") for specs in offer.runs.values() for spec in specs}:
        foreign.append("--local")
    if args.fix and not offer.detours:
        foreign.append("--fix")
    if foreign:
        raise RuntimeError(msg("gate_flag_foreign", pipeline, ", ".join(foreign)))
    if args.done and args.done not in offer.names():
        raise RuntimeError(msg("gate_step_unknown", args.done, ", ".join(sorted(offer.names()))))
    if args.run and args.run not in offer.run_names():
        raise RuntimeError(msg("gate_step_unknown", args.run, ", ".join(offer.run_names())))


def owned(step: Step, run: str) -> dict:
    if not step.spec or step.spec.get("run") != run:
        raise RuntimeError(msg("gate_owned_early", run) + "\n" + step.text)
    return step.spec


def detoured(root: Path, flow: Session, step: Step, args: argparse.Namespace) -> dict:
    detour = (step.spec or {}).get("detour")
    if not detour:
        offer = Offer.of(flow.pipeline)
        raise RuntimeError(msg("gate_release_early", " / ".join(offer.detours)) + "\n" + step.text)
    fix = forge.change(args.fix)
    target = flow.target(detour["into"])
    if fix is None or fix.state != "open" or fix.base != target:
        raise RuntimeError(msg("gate_release_fix_target", args.fix, target))
    head = git(root, "rev-parse", "HEAD")
    if head != fix.head_sha:
        raise RuntimeError(msg("gate_release_fix_head", args.fix, head, fix.head_sha))
    env = {**os.environ, **change_env(fix)}
    command = [executable(part) if part == "python3" else part for part in detour["command"]]
    if subprocess.run([*command, "--base", "origin/" + target], cwd=root, env=env, check=False).returncode:
        raise RuntimeError(msg("gate_release_fix_gates", args.fix))
    return {**detour, "change": args.fix, "from": step.key}


def main_act(root: Path, state: dict, offer: Offer, args: argparse.Namespace) -> None:
    if not (args.done or args.run or args.fix):
        return
    flow = MainSession(root, state)
    step = flow.next()
    if args.done:
        wanted = offer.marks[args.done]
        declaring = [(stage, item) for stage, item in flow.steps
                     if any(engine.variant_spec(value).get("done") == args.done for value in item.get("prompts", {}).values())]
        at = step.key if any(engine.key(*pair) == step.key for pair in flow.steps) else flow.detour.get("from")
        position = next((index for index, pair in enumerate(flow.steps) if engine.key(*pair) == at), None)
        if position is not None and declaring and all(flow.steps.index(pair) < position for pair in declaring):
            return
        if not step.spec or step.spec.get("done") != args.done:
            raise RuntimeError(msg("gate_release_early", " / ".join(wanted)) + "\n" + step.text)
        update(root, state["session"], lambda fresh: fresh["acks"].update({step.key: {"head": step.head}}))
        return
    if args.fix:
        detour = detoured(root, flow, step, args)
        pin(root, state, detour=detour)
        return
    spec = owned(step, args.run)
    pipeline_facts.actions()[spec.get("action", args.run)].run(flow, step, args)


def task_act(root: Path, state: dict, offer: Offer, args: argparse.Namespace) -> dict:
    workspace = Workspace(root)
    data = bound(workspace, state)
    flow = TaskSession(root, state, workspace, data)
    if (args.done or args.run) and not (data and data["path"]):
        unbound = TaskSession(root, state, workspace, None)
        raise RuntimeError(engine.walk((pair for pair in unbound.steps if pair[1].get("guard")), unbound.evaluate).text)
    validate(offer, flow.pipeline, args)
    head = git(Path(data["path"]), "rev-parse", "HEAD") if args.done or args.run else ""
    actions = pipeline_facts.actions()
    changes = []
    if args.run in offer.runs and not offer.free(args.run):
        step = flow.next()
        spec = owned(step, args.run)
        change = actions[spec.get("action", args.run)].run(flow, step, args, head=head)
        changes.append(change)
    elif args.run in offer.runs:
        spec = offer.runs[args.run][0]
        changes.append(actions[spec.get("action", args.run)].run(flow, None, args, head=head))
    outcome = clean = None
    if args.run in offer.commands:
        stage, step = offer.commands[args.run]
        name = engine.key(stage, step)
        green = state["acks"].get(name, {}).get("green", "")
        clean = not dirty(Path(data["path"]))
        outcome = run_command(step, data, state_file(root, state["session"]).with_suffix(f".{args.run}.log"), green)
        changes.append(lambda fresh: fresh["acks"].update(
            {name: {"head": head, **outcome, "green": head if outcome["ok"] and clean else green}}))

    def change(fresh: dict) -> None:
        clarify = fresh["clarify"]
        if args.question:
            clarify.update(questions=clarify.get("questions", []) + args.question, answered=False)
        if args.sdd:
            clarify["sdd"] = args.sdd
        if args.clarified:
            clarify["done"] = True
        fresh["assumptions"] += args.assume
        if args.done:
            stage, step = offer.acks[args.done]
            fresh["acks"][engine.key(stage, step)] = {
                "head": head, "epoch": len({item["head"] for item in fresh["rounds"] if item["head"] != head})}
        for item in changes:
            if item:
                item(fresh)

    return update(root, state["session"], change)


def cli(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="pipeline-run.py next", description=msg("gate_cli"))
    parser.add_argument("pipeline", choices=engine.entry_pipelines())
    parser.add_argument("--session", default="")
    parser.add_argument("--done", default="")
    parser.add_argument("--run", default="", metavar="STEP")
    parser.add_argument("--local", default="", metavar="KEY")
    parser.add_argument("--question", action="append", default=[])
    parser.add_argument("--assume", action="append", default=[])
    parser.add_argument("--clarified", action="store_true")
    parser.add_argument("--sdd", default="")
    parser.add_argument("--wait", action="store_true")
    parser.add_argument("--background", action="store_true")
    parser.add_argument("--leave", action="store_true")
    parser.add_argument("--fix", type=int, default=0, metavar="PR")
    parser.add_argument("--report", type=argparse.FileType("r", encoding="utf-8"), metavar="FILE")
    parser.add_argument("--delegate", default="", metavar="FILE")
    parser.add_argument("--resume", action="store_true")
    args = parser.parse_args(argv)
    root = Path(git(Path.cwd(), "rev-parse", "--show-toplevel"))
    try:
        if args.delegate:
            return delegate(root, args.session, args.delegate, args.resume)
        state = resolve(root, args.session)
        if args.report:
            print(summary(root, state, args.report.read()))
            return 0
        if args.leave:
            forget(root, state["session"])
            print(msg("gate_left", state["session"]))
            return 0
        state = enter(root, state)
        if args.pipeline != state_pipeline(state) and args.pipeline != pipeline_of({}):
            entry_module(args.pipeline)
            if state.get("branch"):
                raise RuntimeError(msg("gate_entry_bound", state["branch"], next_command(state) + " --leave"))
            pin(root, state, entry={**state.get("entry", {}), "pipeline": args.pipeline})
        pipeline = state_pipeline(state)
        offer = Offer.of(pipeline)
        if releasing(state):
            validate(offer, pipeline, args)
            main_act(root, state, offer, args)
            print(waited(root, live(root, state["session"]), args).text)
            return 0
        state = task_act(root, state, offer, args)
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
            subprocess.Popen([sys.executable, str(Path(__file__).with_name("task-worktree.py")), "await-merge",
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
