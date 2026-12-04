from __future__ import annotations

from collections.abc import Callable, Mapping
from pathlib import Path
import re
import subprocess
import threading
import time

from ci_common import BACK_PREFIX, CUT_PREFIX, forge, opened_from, processes, release_branches
from platform_messages import msg
from session_log import shell_command, shell_segments

SQUASH, MERGE, REBASE = "squash", "merge", "rebase"
LOOKUP_SECONDS = 40
GH_METHODS = {"--squash": SQUASH, "-s": SQUASH, "--merge": MERGE, "-m": MERGE, "--rebase": REBASE, "-r": REBASE}
GH_VALUED = {"--subject", "-t", "--body", "-b", "--body-file", "-F", "--author-email", "-A", "--match-head-commit",
             "--repo", "-R"}

Lookup = Callable[[str], "tuple[str, str] | None"]


def roles(branch: str) -> set[str]:
    release, base = release_branches()
    found = {"production"} if branch == release else {"base"} if branch == base else set()
    return found | ({"cut"} if branch.startswith(CUT_PREFIX) else {"back"} if branch.startswith(BACK_PREFIX) else set())


def required(head: str, target: str) -> str:
    into, came = roles(target), roles(head)
    steps = [step for process in processes().values() for step in process["steps"]
             if step.get("method") and set(step.get("merges", {}).get("into", [])) & into]
    exact = [step for step in steps if set(step["merges"].get("from", [])) & came]
    general = [step for step in steps if "from" not in step["merges"]]
    return str((exact or general or [{}])[0].get("method", ""))


def verdict(head: str, target: str, method: str) -> str:
    wanted = required(head, target)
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


def gh_merge(words: list[str], cwd: Path, lookup: Lookup, deadline: float) -> str:
    method, reference, skip = "", "", False
    for word in words:
        if skip:
            skip = False
        elif word in GH_METHODS:
            method = GH_METHODS[word]
        elif word.split("=", 1)[0] in GH_VALUED:
            skip = "=" not in word
        elif not word.startswith("-") and not reference:
            reference = word.rstrip("/").rsplit("/", 1)[-1] if "://" in word else word
    return looked_up(reference or current_branch(cwd), lookup, method, deadline)


def shell_refusal(command: str, cwd: Path, lookup: Lookup, deadline: float) -> str:
    for words in shell_segments(shell_command(command, False)[0]):
        while words and re.fullmatch(r"\w+=.*", words[0]):
            words = words[1:]
        if words and Path(words[0]).name == "gh" and words[1:3] == ["pr", "merge"]:
            found = gh_merge(words[3:], cwd, lookup, deadline)
            if found:
                return found
    return ""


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
