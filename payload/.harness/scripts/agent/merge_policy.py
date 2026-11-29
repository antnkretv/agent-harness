from __future__ import annotations

from collections.abc import Callable, Mapping
from pathlib import Path
import re
import subprocess

import threading
import time

from ci_common import BACK_PREFIX, CUT_PREFIX, forge, opened_from, processes, release_branches
from platform_messages import msg
from session_log import shell_command, shell_segments, without_heredocs

SQUASH, MERGE, REBASE, FAST_FORWARD = "squash", "merge", "rebase", "fast-forward"
LOOKUP_SECONDS = 40
MERGE_CALL = re.compile(r"\b(?:gh[ \t]+pr|glab[ \t]+mr)[ \t]+merge\b|\bgit\b[^\n;&|]*[ \t]merge\b")
CLI = {"gh": ("pr", {"--squash": SQUASH, "-s": SQUASH, "--merge": MERGE, "-m": MERGE, "--rebase": REBASE, "-r": REBASE},
              {"--subject", "-t", "--body", "-b", "--body-file", "-F", "--author-email", "-A", "--match-head-commit",
               "--repo", "-R"}),
       "glab": ("mr", {"--squash": SQUASH, "-s": SQUASH, "--rebase": REBASE, "-r": REBASE},
                {"--message", "-m", "--squash-message", "--sha", "--repo", "-R"})}
GIT_VALUED = {"-C", "-c", "--git-dir", "--work-tree", "--namespace"}
MERGE_VALUED = {"-m", "-F", "--file", "-s", "--strategy", "-X", "--strategy-option", "--into-name", "--cleanup"}

Lookup = Callable[[str], "tuple[str, str] | None"]


def declared(process: str) -> str:
    steps = processes().get(process, {}).get("steps", [])
    return next((str(step["method"]) for step in steps if step.get("id") == "merge" and step.get("method")), "")


def required(head: str, target: str) -> str:
    release, base = release_branches()
    if target == release:
        return declared("release-merge" if head == base or head.startswith(CUT_PREFIX) else "merge")
    if target == base:
        return declared("release-back-merge" if head == release or head.startswith(BACK_PREFIX) else "merge")
    return ""


def verdict(head: str, target: str, method: str) -> str:
    wanted = required(head, target) if head != target else ""
    if not wanted or method == wanted:
        return ""
    return msg("perms_merge_method", head, target, wanted, method or msg("perms_merge_method_none"))


def change_lookup(reference: str) -> tuple[str, str] | None:
    change = forge.change(int(reference)) if reference.isdigit() else opened_from(reference) if reference else None
    return (change.head, change.base) if change else None


def current_branch(cwd: Path) -> str:
    done = subprocess.run(["git", "-C", str(cwd), "rev-parse", "--abbrev-ref", "HEAD"], capture_output=True,
                          encoding="utf-8", check=False)
    return done.stdout.strip() if done.returncode == 0 else ""


def looked_up(reference: str, lookup: Lookup, method: str, deadline: float) -> str:
    result: dict[str, object] = {}

    def read() -> None:
        try:
            result["found"] = lookup(reference)
        except Exception as error:
            result["error"] = error

    reader = threading.Thread(target=read, daemon=True)
    reader.start()
    reader.join(max(0.0, deadline - time.monotonic()))
    if reader.is_alive():
        return msg("perms_merge_unknown", reference or "-", msg("perms_merge_slow", LOOKUP_SECONDS))
    if "error" in result:
        return msg("perms_merge_unknown", reference or "-", result["error"])
    found = result.get("found")
    return verdict(*found, method) if found else msg("perms_merge_unknown", reference or "-", msg("perms_merge_no_change"))


def cli_merge(tool: str, words: list[str], cwd: Path, lookup: Lookup, deadline: float) -> str:
    _, flags, valued = CLI[tool]
    method, reference, skip = MERGE if tool == "glab" else "", "", False
    for word in words:
        if skip:
            skip = False
        elif word in flags:
            method = flags[word]
        elif word.split("=", 1)[0] in valued:
            skip = "=" not in word
        elif not word.startswith("-") and not reference:
            reference = word.rstrip("/").rsplit("/", 1)[-1] if "://" in word else word
    return looked_up(reference or current_branch(cwd), lookup, method, deadline)


def git_merge(words: list[str], cwd: Path) -> str:
    sources, skip = [], False
    for word in words:
        if skip:
            skip = False
        elif word in MERGE_VALUED:
            skip = True
        elif not word.startswith("-"):
            sources.append(word)
    if not sources or {"--abort", "--continue", "--quit"} & set(words):
        return ""
    method = SQUASH if "--squash" in words else FAST_FORWARD if "--ff-only" in words else MERGE
    return verdict(re.sub(r"^(?:refs/remotes/)?origin/", "", sources[0]), current_branch(cwd), method)


def subcommand(words: list[str], cwd: Path) -> tuple[str, list[str], Path]:
    index = 1
    while index < len(words) and words[index].startswith("-"):
        if words[index] == "-C" and index + 1 < len(words):
            cwd = cwd / Path(words[index + 1]).expanduser()
        index += 2 if words[index] in GIT_VALUED else 1
    return (words[index], words[index + 1:], cwd) if index < len(words) else ("", [], cwd)


def segments_refusal(parsed: list[list[str]], cwd: Path, lookup: Lookup, deadline: float) -> str:
    for words in parsed:
        while words and re.fullmatch(r"\w+=.*", words[0]):
            words = words[1:]
        name = Path(words[0]).name if words else ""
        found = ""
        if name == "cd" and len(words) > 1:
            cwd = cwd / Path(words[1]).expanduser()
        elif name in CLI and words[1:3] == [CLI[name][0], "merge"]:
            found = cli_merge(name, words[3:], cwd, lookup, deadline)
        elif name == "git" and subcommand(words, cwd)[0] == "merge":
            _, rest, where = subcommand(words, cwd)
            found = git_merge(rest, where)
        if found:
            return found
    return ""


def shell_refusal(command: str, cwd: Path, lookup: Lookup, deadline: float) -> str:
    script = shell_command(command, False)[0]
    try:
        parsed = shell_segments(script, strict=True)
    except ValueError as error:
        return msg("perms_merge_unparsed", error) if MERGE_CALL.search(without_heredocs(command)) else ""
    found = segments_refusal(parsed, cwd, lookup, deadline)
    kept = set(without_heredocs(script).splitlines())
    rows = [row for row in script.splitlines() if MERGE_CALL.search(row) and row not in kept] if not found else []
    return found or next(filter(None, (segments_refusal(shell_segments(row), cwd, lookup, deadline) for row in rows)), "")


def tool_refusal(name: str, inputs: Mapping[str, object], lookup: Lookup, deadline: float) -> str:
    tools = forge.tools
    merge = tools.merge if tools else None
    if not merge or name != re.sub(r"[^a-z]", "", (tools.prefix + merge.action).lower()) \
            or tools.foreign(inputs, forge.repo()):
        return ""
    return looked_up(str(inputs.get(merge.number) or ""), lookup, str(inputs.get(merge.method) or merge.default),
                     deadline)


def refusal(name: str, inputs: Mapping[str, object], cwd: Path, shell: bool, lookup: Lookup = change_lookup,
            seconds: float = LOOKUP_SECONDS) -> str:
    deadline = time.monotonic() + seconds
    if shell:
        return shell_refusal(str(inputs.get("command") or ""), cwd, lookup, deadline)
    return tool_refusal(name, inputs, lookup, deadline)
