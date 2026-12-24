from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tarfile
import tempfile
import urllib.parse
import urllib.request
from pathlib import Path

from .catalog import GIT, effective, formerly, modules_of, load_catalog, load_kit, load_methodology, manifest_defaults
from .configure import origin_url
from .prompt import answered, rollback
from .install import apply, released_entry, tokens_asked
from .lock_install import archive_build, loader
from .resources import KIT_ENTRY, LOADER, LOCK, PROJECT, Refusal, git, kit_root, kit_tree, load_json, msg, read_lock, repository, say, sha256, staging


@staging
def init(args: argparse.Namespace) -> int:
    return configured(args, change=False)


@staging
def change(args: argparse.Namespace) -> int:
    return configured(args, change=True)


def configured(args: argparse.Namespace, change: bool) -> int:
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
    kit, restore = own_kit(), rollback(root)
    before = load_json(root / PROJECT, msg("no_project", root / PROJECT)) if quiet and (root / PROJECT).is_file() else None
    try:
        problems = answered(root, change, scripted)
        if problems:
            for line in problems:
                print("  - " + line)
            raise Refusal(msg("configure_invalid", PROJECT))
        tokens = tokens_asked(root, kit, effective(json.loads((root / PROJECT).read_text(encoding="utf-8")))) \
            if released_entry() and not change and not quiet else {}
    except Refusal:
        restore()
        raise
    secrets = []
    if quiet and before is not None:
        old, now = settings_of(before), settings_of(json.loads((root / PROJECT).read_text(encoding="utf-8")))
        diverged, removed = drift(old, now)
        secrets = secrets_added(old, now)
        if diverged or removed:
            say("upgrade_settings", ", ".join(removed) or msg("option_none"))
            for line in diverged:
                print("  - " + line)
        for former, current in renamed(before):
            say("upgrade_renamed", former, current)
    given = getattr(args, "archive", None)
    if change and not given:
        return apply(argparse.Namespace(target=args.target, dry_run=False, archive=None, stage_gates=False))
    archive = Path(given).resolve() if given else released(kit, kit["version"])
    try:
        code = apply(argparse.Namespace(target=args.target, dry_run=False, archive=str(archive), stage_gates=False, quiet=quiet,
                                        tokens=tokens, secrets=secrets))
        if code == 0 and not change and not quiet and not released_entry():
            say("apply_next")
        return code
    finally:
        if not given:
            archive.unlink(missing_ok=True)


def settings_of(project: dict) -> dict[str, tuple[object, dict]]:
    return {f"{prefix}.settings.{key}": (value, specs.get(key, {}) if specs is not None else None)
            for prefix, holder, specs in manifest_defaults().setting_holders(project, load_catalog(), load_methodology()["rules"])
            if isinstance(holder.get("settings"), dict) for key, value in holder["settings"].items()}


def renamed(project: dict) -> list[tuple[str, str]]:
    return [(f"modules.{name}.extensions.{former}", f"modules.{name}.extensions.{current}")
            for name, spec in load_catalog()["modules"].items() for former, current in formerly(spec).items()
            if isinstance(entry := modules_of(project).get(name), dict) and former in (entry.get("extensions") or {})]


def secrets_added(old: dict, now: dict) -> list[str]:
    return sorted({value["secret"] for path, (value, _) in now.items()
                   if isinstance(value, dict) and value.get("secret") and old.get(path, (None,))[0] != value})


def drift(old: dict, now: dict) -> tuple[list[str], list[str]]:
    kept = lambda path: path.partition(".")[0] != GIT
    diverged = [f"{path}: {brief(value)} -> {brief(meta['default'])}" for path, (value, meta) in now.items()
                if kept(path) and "default" in (meta or {}) and meta["default"] != value]
    removed = [path for path, (_, meta) in old.items() if kept(path) and path not in now and meta is not None]
    return diverged, removed


BRIEF = 60


def brief(value) -> str:
    text = json.dumps(value, ensure_ascii=False)
    if len(text) <= BRIEF:
        return text
    if not isinstance(value, (list, dict)):
        return text[:BRIEF] + "…"
    items = list(value.items() if isinstance(value, dict) else value)
    packed = lambda count: json.dumps(dict(items[:count]) if isinstance(value, dict) else items[:count], ensure_ascii=False)
    shown = 0
    while shown < len(items) and len(packed(shown + 1)) <= BRIEF:
        shown += 1
    head = packed(shown)[:-1] + ", " if shown else text[0]
    return f"{head}… +{len(items) - shown}{text[-1]}"


@staging
def upgrade(args: argparse.Namespace) -> int:
    root = repository(args.target)
    installed = read_lock(root).get("kit", {})
    if not installed.get("tree"):
        raise Refusal(msg("upgrade_unpinned", LOCK))
    kit = {**own_kit(), **{key: installed[key] for key in ("name", "repository") if installed.get(key)}}
    given = args.new_archive
    archive = Path(given).resolve() if given else released(kit, args.version or latest(kit["repository"]))
    try:
        handed = delegated(root, archive, args.answer)
        return upgraded(root, installed, archive, args.answer) if handed is None else handed
    finally:
        if not given:
            archive.unlink(missing_ok=True)


def delegated(root: Path, archive: Path, answers: list[str]) -> int | None:
    with tempfile.TemporaryDirectory() as folder:
        with tarfile.open(archive) as tar:
            tar.extractall(folder, filter="data")
        tops = [path for path in Path(folder).iterdir() if (path / KIT_ENTRY).is_file()]
        if len(tops) != 1:
            raise Refusal(msg("install_archive_shape", archive))
        if kit_tree(tops[0]) == kit_tree():
            return None
        return subprocess.run([sys.executable, "-B", str(tops[0] / KIT_ENTRY), "upgrade", "--target", str(root),
                               "--new-archive", str(archive), *[f"--answer={answer}" for answer in answers]],
                              cwd=root, check=False).returncode


def upgraded(root: Path, installed: dict, archive: Path, answers: list[str]) -> int:
    _, shipped, tree = archive_build(archive)
    if tree == installed.get("tree"):
        say("upgrade_current", shipped.get("version", ""))
        return 0
    if not read_lock(root)["files"]:
        run("ah.py install", [sys.executable, str(root / LOADER), "install"], root)
    busy = touched(root, shipped)
    if busy:
        raise Refusal(msg("upgrade_dirty", root, ", ".join(busy)))
    ah = loader()
    home = ah.home_of(shipped)
    if not ah.cached(home, tree):
        ah.unpacked(archive, home, tree)
    run("ah.py init", [sys.executable, "-B", str(home / KIT_ENTRY), "init", "--target", str(root), "--archive", str(archive),
                       *[f"--answer={answer}" for answer in answers]], root, show=True, AGENT_HARNESS_COMMAND="upgrade")
    return 0


def touched(root: Path, shipped: dict) -> list[str]:
    written = {LOCK, PROJECT} | {path for path, meta in read_lock(root)["files"].items() if meta.get("role") != "seed"}
    written |= {path for path, meta in shipped.get("files", {}).items()
                if meta.get("role") in ("json", "block") or meta.get("place") == "shell"}
    listed = git(root, "status", "--porcelain", "-z", "--no-renames", "--untracked-files=all")
    return sorted({line[3:] for line in listed.split("\0") if line[3:]} & written)


def own_kit() -> dict:
    return load_kit(kit_root())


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
    done = subprocess.run(command, cwd=cwd, capture_output=not show, text=True, encoding="utf-8", errors="replace",
                          env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1", **env})
    if done.returncode:
        reason = msg("upgrade_step_above") if show else \
            (done.stderr or done.stdout or "").strip()[-2000:] or msg("upgrade_step_code", done.returncode)
        raise Refusal(msg("upgrade_step_failed", step, reason))
    return done
