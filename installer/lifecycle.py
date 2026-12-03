from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import urllib.parse
import urllib.request
from pathlib import Path

from .configure import origin_url
from .prompt import answered, terminal
from .install import apply
from .lock_install import archive_build, loader
from .verify import status
from .resources import GITHOOKS_TASK, LOADER, prior_files, LOCK, PROJECT, Refusal, git, hidden, kit_path, kit_root, kit_tree, load_json, msg, read_lock, repository, say, sha256, slug

UPGRADE_CHANGE = ".harness/scripts/pipeline/kit-upgrade.py"
UPGRADE_KEY = "harness-update"


def init(args: argparse.Namespace) -> int:
    return configured(args, change=False)


def change(args: argparse.Namespace) -> int:
    return configured(args, change=True)


def configured(args: argparse.Namespace, change: bool) -> int:
    if change and not terminal():
        raise Refusal(msg("prompt_terminal", "change"))
    root = repository(args.target)
    if not change and os.environ.get("AGENT_HARNESS_COMMAND") != "upgrade" and not origin_url(root):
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
    say("configure_done", PROJECT)
    given = getattr(args, "archive", None)
    if change and not given:
        return apply(argparse.Namespace(target=args.target, dry_run=False, archive=None, stage_gates=False))
    kit = own_kit()
    archive = Path(given).resolve() if given else released(kit, kit["version"])
    try:
        return apply(argparse.Namespace(target=args.target, dry_run=False, archive=str(archive), stage_gates=False))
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
        return upgraded(args, root, installed, archive)
    finally:
        if not given:
            archive.unlink(missing_ok=True)


def upgraded(args: argparse.Namespace, root: Path, installed: dict, archive: Path) -> int:
    sha, shipped, tree = archive_build(archive)
    version = shipped.get("version", "")
    work, branch, base = root, "", ""
    if not args.no_pr:
        base = args.base or load_json(root / PROJECT, msg("no_project", root / PROJECT)).get("git", {}).get("baseBranch", "develop")
        branch = "chore/" + re.sub(r"-+", "-", f"{UPGRADE_KEY}-{slug(version)}").strip("-")
        if git(root, "branch", "--show-current", check=False) == branch:
            installed = based(root, base) or installed
    previous = installed.get("version", "")
    if tree == installed.get("tree"):
        say("upgrade_current", previous, tree[:12])
        return 0
    ah = loader()
    home = ah.home_of({**shipped, "tree": tree})
    if not ah.cached(home, tree):
        ah.unpacked(archive, home, tree)
    new = [sys.executable, "-B", str(home / "ah.py")]
    if branch:
        switched(root, base, branch)
    if not (root / kit_path(UPGRADE_CHANGE)).is_file():
        run("ah.py install", [sys.executable, str(root / LOADER), "install"], root)
    if read_lock(work)["kit"].get("tree") != tree:
        say("upgrade_overwrites")
        overwritten(work)
        run("ah.py init", new + ["init", "--target", str(work), "--archive", str(archive)], work, show=True,
            AGENT_HARNESS_COMMAND="upgrade")
        for name in projected_skills(work):
            say("upgrade_project_skill", name, name)
        if args.no_pr:
            say("upgrade_done", previous, version, home / "ah.py")
            return 0
    listed = run("git status", ["git", "status", "--porcelain", "-z", "--no-renames", "--untracked-files=all"], work).stdout
    changed = [line[3:] for line in listed.split("\0") if line[1:2] not in ("", " ")]
    forced = [path for path, *_ in hidden(work, prior_files(work, read_lock(work)))]
    title = msg("upgrade_title", version)
    if changed:
        git(work, "add", "--", *changed)
    if forced:
        git(work, "add", "-f", "--", *forced)
    if git(work, "diff", "--cached", "--name-only"):
        run("ah.py verify", new + ["verify", "--target", str(work), "--no-gates"], work, show=True)
        git(work, "-c", f"core.hooksPath={GITHOOKS_TASK}", "commit", "-q", "-m", title)
    if git(work, "rev-parse", "HEAD") != git(work, "rev-parse", f"origin/{branch}", check=False):
        git(work, "-c", f"core.hooksPath={GITHOOKS_TASK}", "push", "-q", "-u", "origin", branch)
    files = git(work, "diff", "--name-only", f"origin/{base}...HEAD").splitlines()
    opened = run("kit-upgrade.py", [sys.executable, str(work / kit_path(UPGRADE_CHANGE)), "--head", branch, "--base", base,
                                    "--title", title, "--previous", previous, "--version", version, "--sha", sha,
                                    "--files", str(len(files))], work)
    say("upgrade_opened", opened.stdout.strip(), branch)
    return 0


def projected_skills(work: Path) -> list[str]:
    kit = sorted(path.name.removeprefix("ah-") for path in (work / ".agents" / "skills").glob("ah-*") if path.is_dir())
    return [name for name in kit if git(work, "ls-files", "--", f".agents/skills/{name}")]


def based(root: Path, base: str) -> dict:
    shown = git(root, "show", f"origin/{base}:{LOCK}", check=False)
    try:
        return json.loads(shown).get("kit", {}) if shown else {}
    except ValueError:
        return {}


def switched(root: Path, base: str, branch: str) -> None:
    if git(root, "branch", "--show-current", check=False) == branch:
        return
    if git(root, "status", "--porcelain", "--untracked-files=normal", check=False):
        raise Refusal(msg("upgrade_dirty", root, branch))
    run("git fetch", ["git", "fetch", "-q", "origin", base], root)
    git(root, "fetch", "-q", "origin", f"+refs/heads/{branch}:refs/remotes/origin/{branch}", check=False)
    if git(root, "rev-parse", "-q", "--verify", f"refs/heads/{branch}", check=False):
        run("git switch", ["git", "switch", "-q", branch], root)
        if git(root, "rev-parse", "-q", "--verify", f"refs/remotes/origin/{branch}", check=False):
            run("git merge", ["git", "merge", "-q", "--ff-only", f"origin/{branch}"], root)
    elif git(root, "rev-parse", "-q", "--verify", f"refs/remotes/origin/{branch}", check=False):
        run("git switch", ["git", "switch", "-q", "-c", branch, "--track", f"origin/{branch}"], root)
    else:
        run("git switch", ["git", "switch", "-q", "-c", branch, f"origin/{base}"], root)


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


def overwritten(work: Path) -> None:
    built = read_lock(work)["kit"].get("tree", "")
    if built == kit_tree():
        status(argparse.Namespace(target=str(work)))
        return
    home = loader().home_of(read_lock(work)["kit"]) if read_lock(work)["kit"].get("version") else None
    if home is None or not (home / "ah.py").is_file():
        say("upgrade_overwrites_unknown", built[:12] or "-")
        return
    done = subprocess.run([sys.executable, "-B", str(home / "ah.py"), "status", "--target", str(work)],
                          cwd=work, env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})
    if done.returncode > 1:
        raise Refusal(msg("upgrade_step_failed", "ah.py status", msg("upgrade_step_above")))


def run(step: str, command: list[str], cwd: Path, show: bool = False, **env: str) -> subprocess.CompletedProcess:
    done = subprocess.run(command, cwd=cwd, capture_output=not show, text=True, encoding="utf-8",
                          env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1", **env})
    if done.returncode:
        reason = msg("upgrade_step_above") if show else \
            (done.stderr or done.stdout or "").strip()[-2000:] or msg("upgrade_step_code", done.returncode)
        raise Refusal(msg("upgrade_step_failed", step, reason))
    return done
