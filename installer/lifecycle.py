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

from .catalog import effective, load_catalog, load_kit, load_methodology
from .configure import origin_url
from .prompt import answered, rollback
from .install import apply, released_entry, tokens_asked
from .lock_install import archive_build, loader
from .resources import KIT_ENTRY, LOADER, LOCK, PROJECT, Refusal, git, kit_root, kit_tree, msg, read_lock, repository, say, sha256, staging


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
    before = json.loads((root / PROJECT).read_text(encoding="utf-8")) if quiet and (root / PROJECT).is_file() else None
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
    if not quiet:
        say("configure_done", PROJECT)
    elif before is not None:
        say("upgrade_settings", *drift(before, json.loads((root / PROJECT).read_text(encoding="utf-8"))))
    given = getattr(args, "archive", None)
    if change and not given:
        return apply(argparse.Namespace(target=args.target, dry_run=False, archive=None, stage_gates=False))
    archive = Path(given).resolve() if given else released(kit, kit["version"])
    try:
        code = apply(argparse.Namespace(target=args.target, dry_run=False, archive=str(archive), stage_gates=False, quiet=quiet,
                                        tokens=tokens))
        if code == 0 and not change and not quiet and not released_entry():
            say("apply_next")
        return code
    finally:
        if not given:
            archive.unlink(missing_ok=True)


def setting_specs() -> dict[str, dict]:
    found = {}
    for name, spec in load_catalog()["modules"].items():
        found[f"modules.{name}.settings"] = spec.get("settings", {})
        for extension, part in spec.get("extensions", {}).items():
            found[f"modules.{name}.extensions.{extension}.settings"] = part.get("settings", {})
    for rule in load_methodology()["rules"]:
        found[f"rules.{rule['id']}.settings"] = rule.get("settings") or {}
    return found


def settings_of(project: dict) -> dict[str, object]:
    found = {}

    def walk(prefix: str, holder: dict) -> None:
        if isinstance(holder.get("settings"), dict):
            found.update({f"{prefix}.settings.{key}": value for key, value in holder["settings"].items()})
        for extension, part in (holder.get("extensions") or {}).items():
            if isinstance(part, dict):
                walk(f"{prefix}.extensions.{extension}", part)

    for group in ("modules", "rules"):
        for name, holder in (project.get(group) or {}).items():
            if isinstance(holder, dict):
                walk(f"{group}.{name}", holder)
    return found


def drift(before: dict, after: dict) -> tuple[str, str]:
    specs, now = setting_specs(), settings_of(after)
    shown = lambda value: json.dumps(value, ensure_ascii=False)
    diverged = []
    for path, value in now.items():
        holder, _, key = path.rpartition(".")
        meta = specs.get(holder, {}).get(key, {})
        if "default" in meta and meta["default"] != value:
            diverged.append(f"{path}: {shown(value)} -> {shown(meta['default'])}")
    removed = [path for path in settings_of(before) if path not in now and path.rpartition(".")[0] in specs]
    return "; ".join(diverged) or msg("option_none"), ", ".join(removed) or msg("option_none")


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
