from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import urllib.parse
import urllib.request
from pathlib import Path

from .configure import origin_url
from .prompt import answered, terminal
from .install import apply
from .lock_install import archive_build, loader
from .resources import LOADER, LOCK, PROJECT, Refusal, git, kit_root, load_json, msg, read_lock, repository, say, sha256


def init(args: argparse.Namespace) -> int:
    return configured(args, change=False)


def change(args: argparse.Namespace) -> int:
    return configured(args, change=True)


def configured(args: argparse.Namespace, change: bool) -> int:
    if change and not terminal():
        raise Refusal(msg("prompt_terminal", "change"))
    root = repository(args.target)
    quiet = os.environ.get("AGENT_HARNESS_COMMAND") == "upgrade"
    if not change and not quiet and not origin_url(root):
        raise Refusal(msg("init_no_origin", root))
    scripted = {}
    for pair in getattr(args, "answer", None) or []:
        key, sign, value = pair.partition("=")
        if not sign or not key.strip():
            raise Refusal(msg("configure_answer_shape", pair))
        scripted[key.strip()] = value
    problems = answered(root, change, scripted)
    if problems:
        for line in problems:
            print("  - " + line)
        raise Refusal(msg("params_invalid", PROJECT))
    if not quiet:
        say("configure_done", PROJECT)
    given = getattr(args, "archive", None)
    if change and not given:
        return apply(argparse.Namespace(target=args.target, dry_run=False, archive=None, stage_gates=False))
    kit = own_kit()
    archive = Path(given).resolve() if given else released(kit, kit["version"])
    try:
        return apply(argparse.Namespace(target=args.target, dry_run=False, archive=str(archive), stage_gates=False, quiet=quiet))
    finally:
        if not given:
            archive.unlink(missing_ok=True)


def upgrade(args: argparse.Namespace) -> int:
    root = repository(args.target)
    installed = read_lock(root).get("kit", {})
    if not installed.get("tree"):
        raise Refusal(msg("upgrade_unpinned", LOCK))
    kit = {**own_kit(), **{key: installed[key] for key in ("name", "repository") if installed.get(key)}}
    given = args.new_archive
    archive = Path(given).resolve() if given else released(kit, args.version or latest(kit["repository"]))
    try:
        return upgraded(root, installed, archive)
    finally:
        if not given:
            archive.unlink(missing_ok=True)


def upgraded(root: Path, installed: dict, archive: Path) -> int:
    _, shipped, tree = archive_build(archive)
    if tree == installed.get("tree"):
        return 0
    if not read_lock(root)["files"]:
        run("ah.py install", [sys.executable, str(root / LOADER), "install"], root)
    busy = touched(root, shipped)
    if busy:
        raise Refusal(msg("upgrade_dirty", root, ", ".join(busy)))
    ah = loader()
    home = ah.home_of({**shipped, "tree": tree})
    if not ah.cached(home, tree):
        ah.unpacked(archive, home, tree)
    run("ah.py init", [sys.executable, "-B", str(home / "ah.py"), "init", "--target", str(root), "--archive", str(archive)],
        root, show=True, AGENT_HARNESS_COMMAND="upgrade")
    for name in projected_skills(root):
        say("upgrade_project_skill", name, name)
    return 0


def touched(root: Path, shipped: dict) -> list[str]:
    written = {LOCK, PROJECT} | {path for path, meta in read_lock(root)["files"].items() if meta.get("role") != "seed"}
    written |= {path for path, meta in shipped.get("files", {}).items()
                if meta.get("role") in ("json", "block") or meta.get("place") == "shell"}
    listed = run("git status", ["git", "status", "--porcelain", "-z", "--no-renames", "--untracked-files=all"], root).stdout
    return sorted({line[3:] for line in listed.split("\0") if line[3:]} & written)


def projected_skills(work: Path) -> list[str]:
    kit = sorted(path.name.removeprefix("ah-") for path in (work / ".agents" / "skills").glob("ah-*") if path.is_dir())
    return [name for name in kit if git(work, "ls-files", "--", f".agents/skills/{name}")]


def own_kit() -> dict:
    return load_json(kit_root() / "kit.json", msg("no_kit", kit_root()))


def latest(source: str) -> str:
    address = urllib.parse.urlsplit(source)
    if address.hostname != "github.com":
        raise Refusal(msg("upgrade_version_needed", source))
    request = urllib.request.Request(f"https://api.github.com/repos{address.path.removesuffix('.git')}/releases/latest",
                                     headers={"Accept": "application/vnd.github+json"})
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    if token:
        request.add_unredirected_header("Authorization", f"Bearer {token}")
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            return json.load(response)["tag_name"].removeprefix("v")
    except (OSError, ValueError, KeyError) as error:
        raise Refusal(msg("upgrade_latest_failed", source, error)) from None


def released(kit: dict, version: str) -> Path:
    ah, pinned = loader(), {**kit, "version": version}
    url = ah.release(pinned) + ".sha256"
    try:
        with urllib.request.urlopen(url, timeout=60) as response:
            published = response.read().decode("utf-8").split()[0]
    except (OSError, IndexError) as error:
        raise Refusal(msg("upgrade_download_failed", url, error)) from None
    try:
        archive = ah.downloaded(pinned)
    except OSError as error:
        raise Refusal(msg("upgrade_download_failed", ah.release(pinned), error)) from None
    if sha256(archive.read_bytes()) != published:
        archive.unlink()
        raise Refusal(msg("upgrade_sha_mismatch", ah.release(pinned), published))
    return archive


def run(step: str, command: list[str], cwd: Path, show: bool = False, **env: str) -> subprocess.CompletedProcess:
    done = subprocess.run(command, cwd=cwd, capture_output=not show, text=True, encoding="utf-8",
                          env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1", **env})
    if done.returncode:
        reason = msg("upgrade_step_above") if show else \
            (done.stderr or done.stdout or "").strip()[-2000:] or msg("upgrade_step_code", done.returncode)
        raise Refusal(msg("upgrade_step_failed", step, reason))
    return done
