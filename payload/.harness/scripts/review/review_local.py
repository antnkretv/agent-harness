from __future__ import annotations

import review_evidence
import review_policy
import review_inputs
import review_verdict
import agent_results
import change_cost
import session_cost
import session_log
import text_data
import text_templates
from agent_models import Outcome, SessionError
from agent_hook import agent
import argparse
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from ci_common import ROOT, SCRIPT_TREE, forge, git, git_run, load_prompt, methodology, msg, say
from manifest import git_prefix
from process_config import phrases
from authorship import sign
from review_inputs import BASE_CONFIG, snapshot
from review_trust import RUNNER, SCRIPTS, FETCH_TIMEOUT, TOOL, fetch, install_kit, pushed

GATE = "check-pipeline.py"

CONTEXT_FILE = "context.md"
INPUT_DIR = "input"

VERDICT = re.compile(r"^\s*[#*_>\s]*VERDICT:\s*(approve|changes)\b", re.I | re.M)

STATE_WORD = methodology("tokens.verdicts")

PLAIN = {0x2010: "-", 0x2011: "-", 0x2012: "-", 0x2013: "-", 0x2014: "-", 0x2015: "-",
         0x2018: "'", 0x2019: "'", 0x201C: '"', 0x201D: '"', 0x00AB: '"', 0x00BB: '"',
         0x2026: "...", 0x00B7: "-", 0x00D7: "x", 0x00A0: " "}

DECOR = re.compile("[\u2190-\u21FF]")
DROP = re.compile("[\u2700-\u27BF\U0001F300-\U0001FAFF\u2600-\u26FF\uFE0F\u200B-\u200D\uFEFF]")


def base_reader(base: str):
    scripts = os.path.join(base, SCRIPT_TREE) if os.path.isdir(os.path.join(base, SCRIPT_TREE)) else SCRIPTS
    path = os.path.normpath(os.path.join(scripts, "..", "lib", "manifest.py"))
    spec = importlib.util.spec_from_file_location("manifest_base", path)
    if spec is None or spec.loader is None:
        raise RuntimeError(msg("local_no_base_reader", path))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def base_script(base: str, name: str) -> Path | None:
    found = sorted(Path(base, SCRIPT_TREE).rglob(name))
    return found[0] if len(found) == 1 else None


def on_base(base: str) -> bool:
    return base_script(base, Path(RUNNER).name) is not None


def local_config(reader, base: str) -> dict:
    read = getattr(reader, "methodology", None)
    try:
        if read is None:
            raise KeyError("methodology")
        read("review.fallback")
    except KeyError:
        if on_base(base):
            raise RuntimeError(msg("local_base_without_block")) from None
        say(TOOL, msg("local_block_from_pr"), sys.stderr)
        read = methodology
    markers = read("tokens.passMarkers")
    fallback = read("review.fallback")
    return {**fallback, "prompt": review_policy.review_prompt("local"), "label": read("review.labels.local"),
            "mark": read("tokens.localRound"),
            "passes": [{**entry, "marker": markers[entry["id"]]} for entry in read("review.passes")]}


def phrase(base: str, name: str) -> str:
    return phrases(base).get(name) or phrases().get(name, "")


def bound(pr: str) -> str:
    prefix = git_prefix()
    branch = git("rev-parse", "--abbrev-ref", "HEAD", check=False)
    registered = git("config", "--get", f"branch.{branch}.{prefix}-pr", check=False)
    if not registered:
        return msg("local_pr_unregistered", branch, pr)
    if registered != str(pr):
        return msg("local_pr_other", branch, registered, pr)
    return ""


def prepare_tree(base_ref: str, head: str, base: str) -> None:
    git("worktree", "add", "--detach", head, "HEAD", hooks=False)
    git("worktree", "add", "--detach", base, base_ref, hooks=False)
    install_kit(base)
    rules = snapshot(base)
    install_kit(head)
    if snapshot(base) != rules:
        raise RuntimeError(msg("local_base_touched", base))


def drop_tree(head: str, base: str) -> None:
    for path in (base, head):
        if os.path.isdir(path):
            git("worktree", "remove", "--force", path, check=False)


def emit_pass(base: str, name: str, pr: str, kind: str, data: str) -> dict:
    gate = base_script(base, GATE)
    if gate is None:
        raise RuntimeError(msg("local_base_gate_missing", name, base, GATE))
    env = dict(os.environ, ReviewInput=data)
    result = subprocess.run([sys.executable, gate, "--emit-pass", name, "--change", pr, "--provider", kind],
                            capture_output=True, text=True, encoding="utf-8", errors="replace",
                            env=env, check=False)
    if result.returncode != 0:
        raise RuntimeError(msg("local_no_prompt", name, result.stderr.strip()))
    try:
        fields = json.loads(result.stdout)
    except ValueError as error:
        raise RuntimeError(msg("local_no_prompt", name, error)) from None
    if not isinstance(fields, dict) or not fields.get("prompt"):
        raise RuntimeError(msg("local_prompt_empty", name))
    return fields


def local_block(base: str, path: str, base_ref: str, reason: str, context: str, missing: str = "") -> str:
    full = os.path.join(base, path)
    if not os.path.exists(full):
        if on_base(base):
            raise RuntimeError(msg("local_base_without_prompt", path))
        full = os.path.join(ROOT, path)
        say(TOOL, msg("local_prompt_from_pr", path), sys.stderr)
    try:
        text = load_prompt(full)
    except OSError as error:
        raise RuntimeError(msg("local_prompt_missing", path, error))

    return text_templates.fill(text, {
        "LocalBaseRef": base_ref,
        "LocalReason": reason,
        "LocalContext": context or missing,
        "LocalContextMissing": missing,
    })


def plain(text: str) -> str:
    return DROP.sub("", DECOR.sub("=>", text.translate(PLAIN)))


def verdict_body(entry: dict, mark: str, reason: str, state: str, body: str, stamp: dict, cost: dict) -> str:
    head = {"ReviewType": entry.get("marker", ""), "ReviewVerdict": STATE_WORD.get(state, state),
            "ReviewMode": reason, "SHA": stamp["SHA"],
            "ReviewRound": stamp.get("Round", "")}
    values = {**head, **cost, "ReviewIcon": review_policy.icon(state),
              "ReviewWorkflow": forge.run_url()}
    frame = len(text_templates.render("review/verdict", {**values, "ReviewResult": ""}))
    text = text_templates.render("review/verdict", {
        **values, "ReviewResult": review_verdict.plain(body.strip(), review_verdict.MAX_BODY - frame)})
    data = {**head, "Task": stamp["Task"], "Provider": stamp["Provider"], "LocalReasonKey": stamp.get("Reason", ""),
            **session_cost.marked(cost),
            "Digest": text_data.digest(text)}
    return f"{text}\n\n{text_templates.mark('review/verdict', data)}\n"


def answer(entry: dict, item: dict, plan: dict, mark: str, journal: str, work: str, stamp: dict, answers: dict) -> dict:
    try:
        runner = agent(plan["provider"])
        items, text = session_log.subagent_answered(runner, journal, item["prompt"], item["response"], answers)
        data = agent_results.json_object(text)
        result, comments = agent_results.verdict(plan["provider"], Outcome(text=text, structured=data)) \
            if isinstance(data, dict) and "verdict" in data else (text, None)
        agent_results.check_classes(plan["provider"], result, agent_results.classes(load_prompt(item["prompt"])))
        same = git("rev-parse", "HEAD") == plan.get("head_sha") and not git("status", "--porcelain", "--untracked-files=no")
        covered = agent_results.coverage(runner, items, Path(plan["head"]), os.path.join(work, INPUT_DIR), journal,
                                         required=bool(journal), others=[ROOT] if same else [])
    except (SessionError, RuntimeError, OSError) as error:
        return {"id": entry["id"], "state": "", "problem": str(error)}
    return format_result(entry, result, mark, plan["reason"], work, covered, stamp, session_cost.values({}, None), comments)


def collect(args: argparse.Namespace, journal: str, answers: dict) -> int:
    work = os.path.abspath(args.work)
    plan = json.loads(Path(work, "round.json").read_text(encoding="utf-8"))
    head, base = plan["head"], plan["base"]
    if (str(plan["pr"]) != str(args.pr) or git_run("merge-base", "--is-ancestor", plan["head_sha"], "HEAD", check=False).returncode
            or git("rev-parse", "HEAD", cwd=head) != plan["head_sha"] or git("rev-parse", "HEAD", cwd=base) != plan["base_sha"]
            or snapshot(head) != plan["snapshot"] or snapshot(base) != plan["base_snapshot"]):
        raise RuntimeError(msg("runtime_review_plan_is_stale_or_its_base_policy_is_missing"))
    values = local_config(base_reader(base), base)
    entries = {entry["id"]: entry for entry in values["passes"]}
    names = [item["id"] for item in plan["passes"]]
    if not names or len(names) != len(set(names)) or set(names) - entries.keys():
        raise RuntimeError(msg("local_unknown_passes", ", ".join(names)))
    stamp = {"SHA": plan["head_sha"], "Provider": plan["provider"], "Task": plan["task_hash"],
             "Round": change_cost.round_of(int(args.pr), plan["head_sha"]), "Reason": plan["reason_key"]}
    results = [answer(entries[item["id"]], item, plan, values["mark"], journal, work, stamp, answers) for item in plan["passes"]]
    for item, result in zip(plan["passes"], results):
        if not journal and not result.get("state"):
            Path(item["response"]).unlink(missing_ok=True)
    failed = report(results, work)
    from pipeline_next import update

    verdicted = [item["id"] for item, result in zip(plan["passes"], results) if result.get("state")]
    update(Path(ROOT), lambda fresh: verdicts(fresh.get("rounds", []), plan["head_sha"], verdicted, args.publish))
    if args.publish:
        publish(int(args.pr), results, values["label"])
    if failed or not args.publish:
        say(TOOL, msg("local_trees_kept", head))
    else:
        drop_tree(head, base)
    return failed


def format_result(entry: dict, text: str, mark: str, reason: str, work: str, covered: object, stamp: dict,
                  cost: dict, comments: list[dict] | None = None) -> dict:
    name = entry["id"]
    if not isinstance(covered, dict) or covered.get("journal") and not agent_results.listed(covered.get("read")):
        return {"id": name, "state": "", "problem": msg("local_no_coverage", name)}
    with open(os.path.join(work, f"{name}.coverage.json"), "w", encoding="utf-8") as handle:
        json.dump(covered, handle, ensure_ascii=False, indent=2)
        handle.write("\n")
    for line in agent_results.coverage_report(covered):
        say(TOOL, f"{name}: {line}")
    found = list(VERDICT.finditer(text))
    if not found or comments is None and (len(found) != 1 or text[found[-1].end():].strip()):
        return {"id": name, "state": "", "problem": msg("local_no_state", name)}

    last = found[-1]
    state = last.group(1).lower()
    body = VERDICT.sub("", text[:last.start()]).strip()
    if state == "changes" and not body:
        return {"id": name, "state": "", "problem": msg("local_changes_empty", name)}
    if comments is None:
        try:
            agent_results.check_body(name, body)
        except SessionError as error:
            return {"id": name, "state": "", "problem": str(error)}
    inline, loose = review_verdict.inline(comments)
    body = "\n".join(part for part in (forge.inline_fallback(body, inline).strip(), "\n".join(loose)) if part)
    normalized_body = text_data.inert(plain(body))
    if normalized_body != body:
        say(TOOL, msg("local_chars_replaced", name))
    path = os.path.join(work, f"{name}.md")
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(verdict_body(entry, mark, reason, state, normalized_body, stamp, cost))
    return {"id": name, "state": state, "path": path}


def foreign_work(args: argparse.Namespace) -> str:
    if not args.work:
        return ""
    workspace, data = task()
    sessions = workspace.session_dir(data).resolve()
    return "" if Path(args.work).resolve().is_relative_to(sessions) else msg("local_work_outside", args.work, sessions)


def task():
    from task_workspace import Workspace

    workspace = Workspace(ROOT)
    return workspace, workspace.validate(Path(ROOT))


def run(args: argparse.Namespace) -> int:
    problem = foreign_work(args) or bound(args.pr) or pushed()
    if problem:
        say(TOOL, problem, sys.stderr)
        return 1

    if git("status", "--porcelain"):
        say(TOOL, msg("runtime_a_committed_clean_source_snapshot_is_required"), sys.stderr)
        return 1
    change = forge.change(int(args.pr))
    if change is None or change.head_sha != git("rev-parse", "HEAD") or not getattr(change, "base_sha", ""):
        say(TOOL, msg("runtime_review_plan_is_stale_or_its_base_policy_is_missing"), sys.stderr)
        return 1
    from pipeline_next import resolve

    state = resolve(Path(ROOT))
    journal = session_log.session_journal(state) if session_log.journaled(state) else ""
    if args.collect:
        return collect(args, journal, state.get("answers", {}))
    base_ref = args.base or change.base_sha
    known = re.fullmatch(r"[a-f0-9]{40}", base_ref) and git(
        "rev-parse", "--verify", "--quiet", base_ref + "^{commit}", check=False)
    if not known and not fetch(base_ref.split("/", 1)[-1]):
        say(TOOL, msg("local_base_stale", FETCH_TIMEOUT, base_ref), sys.stderr)
        return 1
    if git("rev-parse", base_ref) != change.base_sha:
        say(TOOL, msg("runtime_fetched_base_no_longer_matches_the_planned_snapshot"), sys.stderr)
        return 1
    from task_workspace import remove_tree

    workspace, data = task()
    work = str(workspace.review(data, git("rev-parse", "HEAD")))
    kept = {str(path): (path.read_text(encoding="utf-8"), Path(f"{path}.named").read_text(encoding="utf-8"))
            for path in Path(work).glob("*.prompt.md") if Path(f"{path}.named").is_file()}
    drop_tree(os.path.join(work, "head"), os.path.join(work, "head", BASE_CONFIG))
    remove_tree(Path(work))
    git("worktree", "prune")
    os.makedirs(work)
    say(TOOL, msg("local_workdir", work))
    head = os.path.join(work, "head")
    base = os.path.join(head, BASE_CONFIG)
    try:
        prepare_tree(base_ref, head, base)
        return review(args, base_ref, work, head, base, state, kept)
    except BaseException:
        drop_tree(head, base)
        raise


def published(head: str, keys: list[str]) -> set[str]:
    from pipeline_next import update

    found: set[str] = set()

    def change(fresh: dict) -> None:
        entry = next((item for item in reversed(fresh.get("rounds", [])) if item.get("head") == head), None)
        if entry is not None:
            found.update(entry.get("published", ()))
            entry["published"] = sorted(found | set(keys))

    update(Path(ROOT), change)
    return found


def verdicts(rounds: list[dict], head: str, names: list[str], published: bool) -> None:
    entry = next((item for item in reversed(rounds) if item.get("head") == head), None)
    if entry is not None and published:
        entry["passes"] = sorted({*entry.get("passes", ()), *names})


def round_head(rounds: list[dict], name: str, head: str, tree: str) -> str:
    return next((item["head"] for item in reversed(rounds) if item.get("head") and item["head"] != head and name in item.get("passes", ())
                 and git_run("merge-base", "--is-ancestor", item["head"], head, cwd=tree, check=False).returncode == 0), "")


def review(args: argparse.Namespace, base_ref: str, work: str, head: str, base: str, state: dict,
           kept: dict[str, tuple[str, str]]) -> int:
    kind, rounds = state["agent"], state.get("rounds", [])
    values = local_config(base_reader(base), base)
    reason = text_templates.local_round(values["mark"], args.reason)
    entries = values["passes"]
    if not entries:
        say(TOOL, msg("local_no_passes"), sys.stderr)
        return 1

    wanted = args.passes or [entry.get("id") for entry in entries]
    unknown = [name for name in wanted if name not in [entry.get("id") for entry in entries]]
    if unknown:
        say(TOOL, msg("local_unknown_passes", ', '.join(unknown)), sys.stderr)
        return 1
    entries = [entry for entry in entries if entry.get("id") in wanted]
    missing = phrase(base, "local-context-missing")

    data = os.path.join(work, INPUT_DIR)
    context = ""
    if args.context:
        os.makedirs(data, exist_ok=True)
        context = os.path.join(data, CONTEXT_FILE)
        with open(args.context, encoding="utf-8") as source, open(context, "w", encoding="utf-8") as sink:
            sink.write(source.read())
        if not any(entry.get("context") for entry in entries):
            say(TOOL, msg("local_context_unused"), sys.stderr)

    warn_drift(base)
    head_sha, base_sha = git("rev-parse", "HEAD", cwd=head), git("rev-parse", "HEAD", cwd=base)
    review_inputs.write_inputs(head, data, git("merge-base", base_sha, head_sha, cwd=head), head_sha)
    passes = []
    for entry in entries:
        name = entry["id"]
        since = round_head(rounds, name, head_sha, head)
        own = os.path.join(work, f"{name}-input")
        shutil.copytree(data, own)
        review_inputs.write_fixes(head, own, since, head_sha, base_sha)
        fields = emit_pass(base, name, str(args.pr), kind, own)
        given = context if entry.get("context") else ""
        prompt = os.path.join(work, f"{name}.prompt.md")
        session_log.issue(Path(prompt), pass_prompt(fields["prompt"], base, values["prompt"], base_ref, reason, given, missing,
                                                    own), state, kept.get(prompt))
        passes.append({"id": name, "prompt": prompt, "response": os.path.join(work, f"{name}.response.md"), "context": given})
    plan = {"pr": str(args.pr), "head_sha": head_sha, "base_sha": base_sha, "head": head, "base": base,
            "snapshot": snapshot(head), "base_snapshot": snapshot(base), "task_hash": review_evidence.task_hash(int(args.pr)),
            "reason": reason, "reason_key": args.reason, "provider": kind, "passes": passes}
    Path(work, "round.json").write_text(json.dumps(plan, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    say(TOOL, msg("local_trees_kept", head))
    return 0


def publish(number: int, results: list[dict], label: str) -> None:
    login = forge.login()

    def key(text: str) -> tuple[str, str, str]:
        return review_policy.headline(text), review_policy.head_of(text), review_policy.task_of(text)

    seen = {key(note.body) for note in forge.notes(number)
            if (note.author == login or note.member or note.bot) and review_policy.head_of(note.body)}
    posted = 0
    for item in results:
        path = Path(item.get("path") or "")
        text = path.read_text(encoding="utf-8") if item.get("state", True) and path.is_file() else ""
        head, mark = review_policy.head_of(text), "\n".join(key(text))
        if text and key(text) not in seen and mark not in published(head, []):
            forge.comment(number, text)
            published(head, [mark])
            posted += 1
    if posted and label:
        forge.add_label(number, label)


def pass_prompt(text: str, base: str, prompt_path: str, base_ref: str, reason: str, context: str,
                missing: str, data: str) -> str:
    return (text.rstrip() + "\n\n" + local_block(base, prompt_path, base_ref, reason, context, missing)
            + "\n\n" + text_templates.prompt("review/local-inputs", {"LocalInputs": data}))


def report(results: list[dict], work: str) -> int:
    say(TOOL, msg("local_summary"))
    failed = 0
    for item in results:
        if item.get("state"):
            verdict = Path(item["path"])
            verdict.write_text(sign(verdict.read_text(encoding="utf-8")), encoding="utf-8")
            print(f"  {item['id']}: {STATE_WORD.get(item['state'], item['state'])} - {item['path']}")
        else:
            failed = 1
            print(msg("local_no_verdict", item['id'], item.get('problem', '')), file=sys.stderr)
    print(msg("local_verdicts_at", work))
    return failed


def warn_drift(base: str) -> None:
    if not on_base(base):
        say(TOOL, msg("local_script_not_on_base"), sys.stderr)
        return
    paths = {RUNNER, os.path.relpath(os.path.abspath(__file__), ROOT)}
    for relative in sorted(paths):
        twin = Path(base, relative)
        if not twin.is_file() or twin.read_bytes() != Path(ROOT, relative).read_bytes():
            say(TOOL, msg("local_script_drift"), sys.stderr)
            return


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--pr", required=True)
    parser.add_argument("--reason", metavar="KEY")
    parser.add_argument("--pass", dest="passes", action="append", metavar="ID")
    parser.add_argument("--context", metavar="FILE")
    parser.add_argument("--base", metavar="REF")
    parser.add_argument("--work", metavar="DIR")
    parser.add_argument("--collect", action="store_true")
    parser.add_argument("--publish", action="store_true")
    args = parser.parse_args()
    if args.collect != bool(args.work) or args.collect and (args.passes or args.context or args.base or args.reason) \
            or args.publish and not args.collect:
        parser.error(msg("local_collect_args"))
    if not args.collect and not args.reason:
        parser.error(msg("local_reason_required"))
    if args.reason:
        try:
            text_templates.choice("LocalReason", args.reason)
        except ValueError as error:
            parser.error(str(error))

    try:
        return run(args)
    except (RuntimeError, OSError, ValueError, KeyError) as error:
        say(TOOL, str(error), sys.stderr)
        return 1
