from __future__ import annotations
import hashlib
import os
from pathlib import Path
import subprocess
import sys
from ci_common import ROOT, SCRIPT_TREE as SCRIPTS, install_kit as installed_into, linked, msg, placed_digest

BASE_CONFIG = ".review-base"

RUNNER = SCRIPTS + "review/review-local.py"

FETCH_TIMEOUT = 120


def say(message: str, stream=None) -> None:
    print(msg("local_say", os.path.splitext(os.path.basename(RUNNER))[0], message), file=stream or sys.stdout, flush=True)


def say_err(message: str) -> None:
    say(message, sys.stderr)


def git(*args: str, repo: str = ROOT, check: bool = True) -> str:
    result = subprocess.run(["git", "-c", "core.hooksPath=/dev/null", "-c", "core.quotepath=false", "-C", repo, *args],
                            capture_output=True, text=True, encoding="utf-8", check=False)
    if check and result.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)}: {result.stderr.strip() or result.stdout.strip()}")
    return result.stdout.strip()


def install_kit(tree: str | Path) -> None:
    done = installed_into(str(tree))
    if done is not None and done.returncode:
        raise RuntimeError(msg("workspace_install_failed", tree, (done.stderr or done.stdout).strip()))


def file_hash(path: str | Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def verify_packet(saved: dict, work: str) -> None:
    if (any(file_hash(Path(work, path)) != digest for path, digest in saved["packet"].items())
            or any(snapshot(tree) != digest for tree, digest in saved["trees"].items())):
        raise RuntimeError(msg("runtime_review_source_base_or_policy_changed_during_analysis"))


def fetch(ref: str) -> bool:
    try:
        return subprocess.run(["git", "-c", "core.hooksPath=/dev/null", "-C", ROOT, "fetch", "origin", ref],
                              capture_output=True, text=True, encoding="utf-8",
                              check=False, timeout=FETCH_TIMEOUT).returncode == 0
    except subprocess.TimeoutExpired:
        return False


def pushed() -> str:
    branch = git("rev-parse", "--abbrev-ref", "HEAD", check=False)
    if not branch or branch == "HEAD":
        return msg("local_not_on_branch")
    if not fetch(branch):
        return msg("local_origin_silent", branch, FETCH_TIMEOUT)
    if git("rev-parse", "HEAD") != git("rev-parse", "FETCH_HEAD", check=False):
        return msg("local_diverged", branch)
    return ""


def snapshot(repo: str) -> str:
    digest = hashlib.sha256()
    digest.update(git("rev-parse", "HEAD", repo=repo).encode())
    digest.update(git("diff", "--binary", "HEAD", repo=repo).encode())
    for path in git("ls-files", "--others", "--exclude-standard", repo=repo).splitlines():
        if path.startswith(BASE_CONFIG + "/"):
            continue
        full = os.path.join(repo, path)
        digest.update(path.encode())
        if linked(full):
            digest.update(os.readlink(full).encode())
        elif os.path.isfile(full):
            with open(full, "rb") as handle:
                digest.update(handle.read())
    digest.update(placed_digest(repo))
    return digest.hexdigest()
