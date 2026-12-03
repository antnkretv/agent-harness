from __future__ import annotations

import argparse
import json
import shutil
import sys
import tempfile
from pathlib import Path

from .catalog import effective, enabled, load_catalog, stripped, validate
from .documents import json_indent, json_text
from .render import plan, remediation
from .resources import (
    GLOSSARY_RULE_TOOL,
    LOADER,
    LOCK,
    PROJECT,
    Refusal,
    SETTINGS,
    SETTINGS_DEFAULTS,
    git,
    index_modes,
    GITHOOKS,
    kit_path,
    kit_tree,
    prefixes,
    kit_root,
    load_json,
    manifest_rewritten,
    msg,
    read_lock,
    repository,
    say,
)
from .lock_install import archive_build, layer_checked, placed_layer, record_path, recorded
from .state import Installer
from .verify import run_gate

KIT_FIELDS = ("name", "version", "repository", "tree")
CHECK_ALL = ".harness/scripts/check/check-all.py"


def write_lock(root: Path, kit: dict, tree: str) -> None:
    lock = {
        "kit": {key: value for key, value in {**kit, "tree": tree}.items() if key in KIT_FIELDS and value},
        "manifest": git(root, "hash-object", "--", PROJECT),
    }
    (root / LOCK).parent.mkdir(parents=True, exist_ok=True)
    (root / LOCK).write_text(json_text(lock), encoding="utf-8", newline="\n")


def case_collisions(root: Path, paths: list[str]) -> list[str]:
    planned = {prefix.casefold(): prefix for path in paths for prefix in prefixes(path)}
    found = set()
    for tracked in index_modes(root):
        for prefix in prefixes(tracked):
            mine = planned.get(prefix.casefold())
            if mine is not None and mine != prefix:
                found.add(msg("apply_case_pair", prefix, mine))
                break
    return sorted(found)


def manifest_trimmed(root: Path) -> list[str]:
    changed = []
    target = root / PROJECT
    raw = target.read_bytes() if target.is_file() else b""
    project = json.loads(raw) if raw else None
    trimmed = stripped(project) if isinstance(project, dict) else project
    if trimmed != project:
        target.write_text(json_text(trimmed, json_indent(raw)), encoding="utf-8", newline="\n")
        changed.append(PROJECT)
    return changed


PROJECT_AREAS = (".harness/project/",)


def kit_squatters(root: Path, planned: list) -> list[str]:
    own = {item.path for item in planned if item.place != "lock"}
    return [path for path in index_modes(root)
            if path.startswith(".harness/") and not path.startswith(PROJECT_AREAS) and path not in own]


def stage_gates(root: Path, project: dict) -> tuple[list[str], list[str]]:
    base = "origin/" + str(project.get("git", {}).get("baseBranch") or "develop")
    if not git(root, "rev-parse", "--verify", "--quiet", base, check=False):
        base = "HEAD"
    with tempfile.TemporaryDirectory() as folder:
        out = Path(folder) / "stage.json"
        done = run_gate(root, [sys.executable, kit_path(CHECK_ALL), "--base", base, "--stage", str(out)])
        if not out.is_file():
            return [], [msg("stage_not_run", CHECK_ALL, (done.stderr or done.stdout).strip()[-400:])]
        result = json.loads(out.read_text(encoding="utf-8"))
    failed, left = result["failed"], result["left"]

    def edit(data: dict) -> dict | None:
        rules = data.setdefault("rules", {})
        listed = rules.setdefault("disabled", [])
        known = {entry.get("id") for entry in listed if isinstance(entry, dict)}
        added = [name for name in failed if name not in known]
        if not added:
            return None
        listed += [{"id": name, "reason": msg("stage_reason"), "replacement": msg("stage_replacement")} for name in added]
        return {"rules": rules}

    manifest_rewritten(root, edit)
    return failed, left


def apply(args: argparse.Namespace) -> int:
    quiet = getattr(args, "quiet", False)
    root = repository(args.target)
    kit_dir = kit_root()
    kit = load_json(kit_dir / "kit.json", msg("no_kit", kit_dir))
    catalog = load_catalog()
    project = effective(load_json(root / PROJECT, msg("no_project", root / PROJECT)))
    problems = validate(project, root, catalog)
    if problems:
        for line in problems:
            print("  - " + line)
        raise Refusal(msg("params_invalid", PROJECT))
    beyond = sorted(enabled(project) - set(kit.get("packed", {}).get("paths", enabled(project))))
    if beyond:
        raise Refusal(msg("packed_beyond", ", ".join(beyond)))
    lock = read_lock(root)
    installed = lock.get("kit", {})
    tree = kit_tree()
    if args.archive:
        _, shipped, packed = archive_build(Path(args.archive).resolve())
        if packed != tree or shipped.get("version") != kit.get("version"):
            raise Refusal(msg("apply_archive_other", args.archive, kit_dir))
        tree = packed
    elif not tree:
        say("apply_unpinned", LOCK)
    trimmed = [] if args.dry_run else manifest_trimmed(root)
    if trimmed:
        project = effective(load_json(root / PROJECT, msg("no_project", root / PROJECT)))
    if installed.get("version") == kit.get("version") and installed.get("tree") and tree and installed["tree"] != tree:
        say("apply_same_version", kit["version"], installed["tree"][:12], tree[:12])
    planned = list(plan(kit_dir, kit, catalog, project, root, lock))
    collisions = case_collisions(root, [item.path for item in planned])
    if collisions:
        for line in collisions:
            print("  - " + line)
        raise Refusal(msg("apply_case_collision"))
    placed = set(recorded(record_path(root)).get("files", {}))
    shipped = frozenset(kit["files"])
    installer = Installer(root, True, placed, shipped)
    installer.shell(planned, lock)
    if not args.dry_run:
        layer_checked(root, planned)
        installer = Installer(root, False, placed, shipped)
        installer.shell(planned, lock)
        outside = {item.path for item in planned if item.place != "shell"}
        untracked = sorted(path for path in index_modes(root) if path in outside)
        if untracked:
            git(root, "rm", "-q", "--cached", "--", *untracked)
        moved = placed_layer(root, planned, kit, tree, quiet)
        installer.report += moved.report + [(path, msg("state_updated")) for path in trimmed]
        installer.warnings += [msg("apply_own_in_kit", path) for path in kit_squatters(root, planned)]
        installer.unchanged += moved.unchanged
        write_lock(root, kit, tree)
        if not (root / SETTINGS).exists() and (root / kit_path(SETTINGS_DEFAULTS)).is_file():
            shutil.copyfile(root / kit_path(SETTINGS_DEFAULTS), root / SETTINGS)
            installer.report.append((SETTINGS, msg("state_created")))
        if "prose/vale" in enabled(project):
            built = run_gate(root, [sys.executable, kit_path(GLOSSARY_RULE_TOOL), "--glossary"])
            if built.returncode:
                installer.warnings.append(msg("glossary_rule_failed", GLOSSARY_RULE_TOOL, (built.stderr or built.stdout).strip()))
        if "githooks" in enabled(project):
            git(root, "config", "core.hooksPath", GITHOOKS, check=False)
        elif git(root, "config", "--local", "--get", "core.hooksPath", check=False) == GITHOOKS:
            git(root, "config", "--unset", "core.hooksPath", check=False)
        if args.archive:
            loaded = run_gate(root, [sys.executable, LOADER, "install", "--archive", str(Path(args.archive).resolve())])
            if not quiet:
                print(loaded.stdout, end="")
            if loaded.returncode:
                raise Refusal(msg("apply_loader_failed", LOADER, (loaded.stderr or loaded.stdout).strip()))
        if not installed or args.stage_gates:
            say("stage_running", CHECK_ALL)
            staged, left = stage_gates(root, project)
            write_lock(root, kit, tree)
    for path, state in ([] if quiet else installer.report) + installer.notes:
        print(f"  {state:<14} {path}")
    if not quiet:
        say("apply_summary", len(installer.report) + len(installer.notes) + installer.unchanged, len(installer.report))
    remedies = installer.warnings + (remediation(root, project))
    if remedies:
        say("apply_remediation")
        for line in remedies:
            print("  - " + line)
    if not args.dry_run and (not installed or args.stage_gates):
        if staged:
            say("stage_disabled", ", ".join(staged))
        if left:
            say("stage_left")
            for line in left:
                print("  - " + line)
        if not staged and not left:
            say("stage_clean")
    if not args.dry_run and not quiet:
        say("apply_next")
    return 0
