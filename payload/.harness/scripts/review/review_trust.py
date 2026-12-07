# Общее для локального круга ревью: fetch с таймаутом, сверка пакета и выложенной ветки.
from __future__ import annotations
import os
from pathlib import Path
import subprocess
from ci_common import SCRIPT_TREE as SCRIPTS, file_hash, git, git_run, install_kit as installed_into, msg
from review_inputs import snapshot

RUNNER = SCRIPTS + "review/review-local.py"

# Локальный круг поднимают, когда сеть уже подвела.
FETCH_TIMEOUT = 120
TOOL = os.path.splitext(os.path.basename(RUNNER))[0]


def install_kit(tree: str | Path) -> None:
    done = installed_into(str(tree))
    if done is not None and done.returncode:
        raise RuntimeError(msg("workspace_install_failed", tree, (done.stderr or done.stdout).strip()))


def verify_packet(saved: dict, work: str) -> None:
    if (any(file_hash(Path(work, path)) != digest for path, digest in saved["packet"].items())
            or any(snapshot(tree) != digest for tree, digest in saved["trees"].items())):
        raise RuntimeError(msg("runtime_review_source_base_or_policy_changed_during_analysis"))


def fetch(ref: str) -> bool:
    try:
        return git_run("fetch", "origin", ref, check=False, hooks=False, timeout=FETCH_TIMEOUT).returncode == 0
    except subprocess.TimeoutExpired:
        return False


def pushed() -> str:
    branch = git("rev-parse", "--abbrev-ref", "HEAD", check=False)
    if not branch or branch == "HEAD":
        return msg("local_not_on_branch")
    # Голову PR мог сдвинуть прогон CI: вердикт на дереве без последнего коммита засчитался бы как удаленный.
    if not fetch(branch):
        return msg("local_origin_silent", branch, FETCH_TIMEOUT)
    if git("rev-parse", "HEAD") != git("rev-parse", "FETCH_HEAD", check=False):
        return msg("local_diverged", branch)
    return ""
