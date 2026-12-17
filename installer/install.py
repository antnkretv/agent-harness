from __future__ import annotations

import argparse
import json
import os
import runpy
import shutil
import sys
import tempfile
from pathlib import Path

from .catalog import effective, enabled, ignored_found, is_on, load_catalog, load_kit, load_methodology, manifest_defaults, validate
from .documents import json_text
from .render import VALE_CONFIG, VALE_GLOSSARY, plan, remediation
from .resources import (
    agent_links,
    LOADER,
    LOCK,
    PROJECT,
    Refusal,
    SETTINGS,
    SETTINGS_DEFAULTS,
    git,
    ignored_lines,
    index_modes,
    GITHOOKS,
    GITIGNORE,
    kit_path,
    kit_tree,
    prefixes,
    kit_root,
    layer_manifest,
    load_json,
    loader,
    manifest_rewritten,
    msg,
    read_lock,
    repository,
    say,
    stage_changed,
    worktree_state,
)
from .lock_install import archive_build, gitignored, kit_copied, layer_checked, placed_layer, record_path, recorded
from .state import Installer
from .verify import TOKEN_UNCHECKED, run_gate, stack_files, token_needs, token_state

KIT_FIELDS = ("name", "version", "repository", "tree")
PAYLOAD_TOKENS = "payload/.harness/lib/tokens.py"
CHECK_ALL = kit_path(".harness/scripts/check/check-all.py")
GLOSSARY_RULE = kit_path(".harness/scripts/check/vale-lint.py")
PROVISIONING = kit_path(".harness/utils/provisioning/scripts/")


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


PROJECT_AREAS = (".harness/project/",)


def kit_squatters(root: Path, planned: list) -> list[str]:
    own = {item.path for item in planned if item.place != "lock"}
    return [path for path in index_modes(root)
            if path.startswith(".harness/") and not path.startswith(PROJECT_AREAS) and path not in own
            and os.path.lexists(root / path)]


def check_tail() -> int:
    return runpy.run_path(str(kit_root() / "payload" / ".harness" / "scripts" / "check" / "check-all.py"))["TAIL"]


def stage_gates(root: Path, project: dict) -> dict[str, list[str]]:
    base = "origin/" + str(project.get("git", {}).get("settings", {}).get("baseBranch") or "develop")
    if not git(root, "rev-parse", "--verify", "--quiet", base, check=False):
        base = "HEAD"
    stack = run_gate(root, ["bash", PROVISIONING + "ensure-stack.sh"])
    missing = [line for line in stack.stderr.splitlines() if line.startswith("stack: ")]
    with tempfile.TemporaryDirectory() as folder:
        out = Path(folder) / "stage.json"
        done = run_gate(root, ["bash", "-c", '. "$1" && shift && exec "$@"', "-", PROVISIONING + "toolchain-env.sh",
                               sys.executable, CHECK_ALL, "--base", base, "--stage", str(out)])
        if not out.is_file():
            return {"failed": [], "roles": [], "left": [], "tails": {},
                    "unchecked": missing + [msg("stage_not_run", CHECK_ALL, (done.stderr or done.stdout).strip()[-check_tail():])]}
        result = json.loads(out.read_text(encoding="utf-8"))
    result["unchecked"] = missing + result["unchecked"]
    def edit(data: dict) -> dict | None:
        holders = [(data.setdefault("rules", {}).setdefault(name, {}), name) for name in result["failed"]]
        apps = {app.get("id"): app for app in data.get("apps", []) if isinstance(app, dict)}
        holders += [(apps[app]["entries"][role], f"{app}/{role}") for app, role in (item.split("/") for item in result["roles"])]
        added = [(holder, key) for holder, key in holders if holder.get("enabled") is not False]
        for holder, key in added:
            holder["enabled"] = False
            if reason := result.get("reasons", {}).get(key):
                holder["reason"] = reason
        return added or None

    manifest_rewritten(root, edit)
    return result


def disabled_tools(project: dict) -> list[str]:
    roles = [f"apps.{app['id']}.entries.{role}" for app in project.get("apps", [])
             for role, entry in layer_manifest()["app_entries"](app).items() if "off" in entry]
    return roles + [f"rules.{rule}" for rule, entry in project.get("rules", {}).items() if manifest_defaults().switched_off(entry)]


STAGE_SHOWN = 5
ENTRY, RELEASE_ENTRY = "AGENT_HARNESS_ENTRY", "release"
SKILL = "skills/harness-init/SKILL.md"


def uncommitted(root: Path) -> list[str]:
    if not git(root, "rev-parse", "--verify", "--quiet", "HEAD", check=False):
        return ["HEAD"]
    listed = git(root, "status", "--porcelain", "-z", "--untracked-files=no", check=False).split("\0")
    return sorted(entry[3:] for entry in listed if len(entry) > 3 and not entry[3:].startswith(".harness/"))


def write_layer(root: Path, planned: list, lock: dict, placed: set, kit: dict, tree: str, quiet: bool,
                warned: bool, copied: bool) -> tuple[Installer, Installer]:
    layer_checked(root, planned)
    installer = Installer(root, False, placed)
    installer.shell(planned, lock, kit)
    glossary = root / VALE_GLOSSARY
    if glossary.is_file() and VALE_CONFIG not in {item.path for item in planned}:
        installer.remove(glossary)
        installer.report.append((VALE_GLOSSARY, msg("state_retired")))
    outside = {item.path for item in planned if item.place != "shell"}
    untracked = sorted(path for path in index_modes(root) if path in outside)
    if untracked:
        git(root, "rm", "-q", "--cached", "--", *untracked)
    return installer, placed_layer(root, planned, kit, tree, quiet, warned, gitignored(planned), copied)


def filled_defaults(root: Path, data: dict, catalog: dict) -> dict | None:
    paths, added = enabled(effective(data)), False
    for _, holder, specs in manifest_defaults().setting_holders(data, catalog, load_methodology()["rules"]):
        if specs is None or not is_on(holder):
            continue
        values = holder.get("settings") if isinstance(holder.get("settings"), dict) else {}
        missing = {key: value for key, value in manifest_defaults().setting_defaults(specs, paths).items()
                   if key not in values}
        if missing:
            holder["settings"] = {**values, **missing}
            added = True
    if not isinstance(data.get("ignored"), list):
        data["ignored"], added = ignored_found(root, data, catalog), True
    return data if added else None


def apply(args: argparse.Namespace) -> int:
    quiet = getattr(args, "quiet", False)
    root = repository(args.target)
    before = {} if args.dry_run else worktree_state(root)
    gated = False
    kit_dir = kit_root()
    kit = load_kit(kit_dir)
    catalog = load_catalog()
    if not args.dry_run:
        manifest_rewritten(root, lambda data: filled_defaults(root, data, catalog))
    raw = load_json(root / PROJECT, msg("no_project", root / PROJECT))
    project = effective(raw)
    problems = validate(raw, root, catalog)
    if problems:
        for line in problems:
            print("  - " + line)
        raise Refusal(msg("params_invalid", PROJECT))
    beyond = sorted(enabled(project) - set(kit.get("packed", {}).get("paths", enabled(project))))
    if beyond:
        raise Refusal(msg("packed_beyond", ", ".join(beyond)))
    lock = read_lock(root)
    installed = lock.get("kit", {})
    pending = uncommitted(root) if args.stage_gates else []
    released = released_entry()
    shown = not quiet and not released
    tree = kit_tree()
    if args.archive:
        _, shipped, packed = archive_build(Path(args.archive).resolve())
        if packed != tree or shipped.get("version") != kit.get("version"):
            raise Refusal(msg("apply_archive_other", args.archive, kit_dir))
        tree = packed
    elif not tree:
        say("apply_unpinned", LOCK)
    if installed.get("version") == kit.get("version") and installed.get("tree") and tree and installed["tree"] != tree:
        say("apply_same_version", kit["version"], installed["tree"][:12], tree[:12])
    planned = list(plan(kit_dir, kit, catalog, project, root, lock))
    collisions = case_collisions(root, [item.path for item in planned])
    if collisions:
        for line in collisions:
            print("  - " + line)
        raise Refusal(msg("apply_case_collision"))
    placed = set(recorded(record_path(root)).get("files", {})) if (root / LOCK).exists() else set()
    installer = Installer(root, True, placed)
    installer.shell(planned, lock, kit)
    written = {path for path, _ in installer.report}
    hidden = ignored_lines(root, [item.path for item in planned if item.place == "shell"
                                  and (item.path in written or (root / item.path).is_file())])
    if hidden:
        for line in hidden:
            print("  - " + line)
        raise Refusal(msg("apply_ignored"))
    if not args.dry_run:
        installer, moved = write_layer(root, planned, lock, placed, kit, tree, quiet, not released, kit_copied(project))
        installer.report += moved.report
        installer.warnings += [msg("apply_own_in_kit", path) for path in kit_squatters(root, planned)]
        installer.unchanged += moved.unchanged
        write_lock(root, kit, tree)
        if not (root / SETTINGS).exists() and (root / kit_path(SETTINGS_DEFAULTS)).is_file():
            shutil.copyfile(root / kit_path(SETTINGS_DEFAULTS), root / SETTINGS)
            installer.report.append((SETTINGS, msg("state_created")))
        built = run_gate(root, [sys.executable, GLOSSARY_RULE, "--glossary"]) if VALE_CONFIG in {item.path for item in planned} else None
        if built and built.returncode:
            installer.warnings.append(msg("glossary_rule_failed", GLOSSARY_RULE, (built.stderr or built.stdout).strip()))
        git(root, "config", "core.hooksPath", GITHOOKS, check=False)
        agent_links().retire(root)
        if args.archive:
            loaded = run_gate(root, [sys.executable, LOADER, "install", "--archive", str(Path(args.archive).resolve())])
            if shown:
                print(loaded.stdout, end="")
            if loaded.returncode:
                raise Refusal(msg("apply_loader_failed", LOADER, (loaded.stderr or loaded.stdout).strip()))
        if args.stage_gates and not pending:
            stage_changed(root, before)
            gated = True
            staged = stage_gates(root, project)
            project = effective(load_json(root / PROJECT, msg("no_project", root / PROJECT)))
            write_lock(root, kit, tree)
            git(root, "add", "--", PROJECT, LOCK)
    if shown and installer.dropped:
        print(f"{GITIGNORE}: {', '.join(installer.dropped)} - {msg('state_retired')}")
    if shown:
        say("apply_summary", len(installer.report) + installer.notes + installer.unchanged, len(installer.report))
    secrets = getattr(args, "secrets", [])
    remedies = [] if released else installer.warnings + remediation(root, project) + [found.text for found in stack_files(root, project)] \
        + ([msg("remediation_secrets", ", ".join(secrets))] if secrets else [])
    if remedies:
        say("apply_remediation")
        for line in remedies:
            print("  - " + line)
    if not args.dry_run and pending:
        say("stage_uncommitted", ", ".join(pending[:STAGE_SHOWN]))
    elif not args.dry_run and args.stage_gates:
        for name, tail in staged["tails"].items():
            say("stage_tail", name)
            print("\n".join("    " + line for line in tail.splitlines()))
        for kind in ("unchecked", "left"):
            if staged[kind]:
                say(f"stage_{kind}")
                for line in staged[kind]:
                    print("  - " + line)
        if not any(staged.values()):
            say("stage_clean")
        if tools := ", ".join(disabled_tools(project)):
            say("stage_disabled", tools)
            say("stage_request", tools)
    if not args.dry_run and released:
        if args.archive:
            kept(Path(args.archive), loader().home_of(kit).parent)
        for name, value in getattr(args, "tokens", {}).items():
            stored(root / SETTINGS, name, value)
        say("apply_release_next", skill_path(loader().home_of(kit) / SKILL))
    if not args.dry_run and not gated:
        stage_changed(root, before)
    return 0


def released_entry() -> bool:
    return os.environ.get(ENTRY) == RELEASE_ENTRY


def tokens_asked(root: Path, kit: dict, project: dict) -> dict[str, str]:
    from .prompt import questionary, terminal

    script = kit_root() / PAYLOAD_TOKENS
    given, library = {}, None
    for name, required in token_needs(kit, project):
        if token_state(root, name, script)[0] in (0, TOKEN_UNCHECKED):
            continue
        if not terminal():
            if required:
                raise Refusal(msg("token_terminal", name))
            continue
        library = library or questionary()
        value = token_asked(library, root, script, name, required)
        if value:
            given[name] = value
    return given


def token_asked(library, root: Path, script: Path, name: str, required: bool) -> str:
    empty = False
    while True:
        try:
            value = (library.password(msg("token_prompt", name)).unsafe_ask() or "").strip()
        except KeyboardInterrupt:
            value = None
        if value is None or not value and (empty or not required):
            if required:
                raise Refusal(msg("token_aborted", name))
            return ""
        if not value:
            empty = True
            rights = run_gate(root, [sys.executable, str(script), "--rights", name]).stdout.strip()
            print(f"{name}: {msg('token_empty', rights)}")
            continue
        code, text = token_state(root, name, script, value)
        print(f"{name}: {text}")
        if code != 1:
            return value


def stored(path: Path, name: str, value: str) -> None:
    lines = path.read_text(encoding="utf-8").splitlines() if path.is_file() else []
    kept = [line for line in lines if line.partition("=")[0].strip() != name]
    path.write_text("\n".join([*kept, f"{name}={value}"]) + "\n", encoding="utf-8", newline="\n")
    path.chmod(0o600)


def kept(archive: Path, home: Path) -> None:
    for source in (archive, archive.with_name(archive.name + ".sha256")):
        if (home / source.name).resolve() != source.resolve():
            shutil.copyfile(source, home / source.name)


def skill_path(path: Path) -> str:
    home = Path.home()
    if os.name != "nt" and path.is_relative_to(home):
        return "~/" + path.relative_to(home).as_posix()
    return str(path)
