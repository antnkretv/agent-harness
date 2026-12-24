from __future__ import annotations

import argparse
import gzip
import json
import re
import shutil
import tarfile
from pathlib import Path

from .catalog import SOURCE_KEYS, enabled, load_kit, shipped_bytes, wanted
from .configure import answers_from, configured, known_id
from .documents import json_text
from .questions import Pending, Session
from .render import absent_entries, fragment_folder, registry_pruner
from .resources import (
    CATALOG,
    KIT_ENTRY,
    KIT_MANIFEST,
    CONFIG,
    Refusal,
    kit_root,
    load_json,
    msg,
    say,
    sha256,
    runtime_files,
)

STACKS = "stacks"
DIGEST_SHOWN = 8


def config_decisions(source: Path, catalog: dict) -> tuple[dict, dict, list[str]]:
    data = load_json(source, msg("no_config", source))
    known = list(catalog["stacks"])
    if isinstance(data.get("decisions"), dict):
        given = dict(data["decisions"])
        stacks = given.pop(STACKS, [])
        if not isinstance(stacks, list) or set(stacks) - set(known):
            raise Refusal(msg("configure_bad_answer", STACKS, msg("answer_not_option", stacks, ", ".join(known))))
        for key in given:
            known_id(key, catalog)
    elif isinstance(data.get("modules"), dict):
        given = answers_from(data, catalog)
        stacks = [stack for stack in known if any(isinstance(app, dict) and app.get("stack") == stack for app in data.get("apps", []))]
    else:
        raise Refusal(msg("pack_config_shape", source))
    session = Session(catalog, None, {key: {"value": value, "by": "owner"} for key, value in given.items()},
                      given, inferring=True, settled=True)
    try:
        modules = configured(session)["modules"]
    except Pending as stop:
        raise Refusal(msg("pack_undecided", stop.question.id, stop.question.text)) from None
    facts = sorted(set(given) - session.seen) if isinstance(data.get("decisions"), dict) else []
    if facts:
        raise Refusal(msg("pack_not_decision", ", ".join(facts)))
    decided = {**session.decided, **({STACKS: [stack for stack in known if stack in stacks]} if stacks else {})}
    return dict(sorted(decided.items())), modules, stacks


def put(path: Path, data: bytes, executable: bool) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    path.chmod(0o755 if executable else 0o644)


def own_version(kit: dict, file: str) -> bool:
    name = re.escape(f"{kit['name']}-{kit['version']}")
    return bool(re.fullmatch(rf"{name}(-[0-9a-f]{{{DIGEST_SHOWN}}})?\.tar\.gz", file))


def archive(folder: Path) -> Path:
    kit = load_kit(folder)
    executables = {KIT_ENTRY} | {"payload/" + path for path, meta in kit["files"].items() if meta.get("executable")}
    target = folder.with_name(folder.name + ".tar.gz")
    with target.open("wb") as raw, gzip.GzipFile(filename="", mode="wb", fileobj=raw, mtime=0, compresslevel=9) as zipped, \
            tarfile.open(fileobj=zipped, mode="w", format=tarfile.PAX_FORMAT) as tar:
        for path in sorted([folder, *folder.rglob("*")], key=lambda p: p.relative_to(folder.parent).as_posix()):
            info = tar.gettarinfo(str(path), arcname=path.relative_to(folder.parent).as_posix())
            info.uid = info.gid = 0
            info.uname = info.gname = ""
            info.mtime = 0
            info.mode = 0o755 if path.is_dir() or path.relative_to(folder).as_posix() in executables else 0o644
            if path.is_file():
                with path.open("rb") as handle:
                    tar.addfile(info, handle)
            else:
                tar.addfile(info)
    return target


def fresh_folder(folder: Path) -> None:
    if folder.exists():
        if not (folder / KIT_MANIFEST).is_file() and (not folder.is_dir() or any(folder.iterdir())):
            raise Refusal(msg("pack_foreign", folder))
        shutil.rmtree(folder)
    folder.mkdir(parents=True)


def pack_kit(kit_dir: Path, source: Path, out: Path) -> Path:
    kit = load_kit(kit_dir)
    if kit.get("packed"):
        raise Refusal(msg("pack_full_kit", kit_dir))
    catalog = load_json(kit_dir / CATALOG, msg("no_kit", kit_dir / CATALOG))
    decisions, modules, stacks = config_decisions(source, catalog)
    project = {"modules": modules, "apps": [{"stack": stack} for stack in stacks]}
    paths = enabled(project)
    config = json.dumps({"decisions": decisions}, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    digest = sha256(config.encode("utf-8"))
    name = f"{kit['name']}-{kit['version']}-{digest[:DIGEST_SHOWN]}"
    folder = out / name
    fresh_folder(folder)
    prune = registry_pruner(kit_dir, kit, paths)
    files = {}
    for path, meta in sorted(kit["files"].items()):
        if not wanted(meta, paths):
            continue
        files[path] = meta
        put(folder / "payload" / path, prune(path, shipped_bytes(kit_dir, kit, path, meta)), bool(meta.get("executable")))
    extras = list(runtime_files(kit_dir))
    extras += sorted(path.relative_to(kit_dir).as_posix() for path in (kit_dir / "skills").rglob("*") if path.is_file())
    for module_path in sorted(paths):
        fragments = kit_dir / "fragments" / fragment_folder(module_path)
        extras += sorted(path.relative_to(kit_dir).as_posix() for path in fragments.rglob("*") if path.is_file())
    for path in extras:
        put(folder / path, (kit_dir / path).read_bytes(), path == KIT_ENTRY)
    put(folder / CONFIG, config.encode("utf-8"), False)
    shipped = {key: value for key, value in kit.items() if key not in ("files", "dependencies", *SOURCE_KEYS)}
    shipped["files"] = files
    shipped["dependencies"] = [item for item in kit.get("dependencies", []) if wanted(item, paths)]
    shipped["absent"] = {path: {key: meta[key] for key in ("module", "also") if key in meta}
                         for path, meta in sorted(absent_entries(kit, paths).items())}
    shipped["packed"] = {"config": digest, "paths": sorted(paths)}
    put(folder / KIT_MANIFEST, json_text(shipped).encode("utf-8"), False)
    return archive(folder)


def pack(args: argparse.Namespace) -> int:
    packed = pack_kit(kit_root(), Path(args.config).resolve(), Path(args.out).resolve())
    say("pack_done", packed, sha256(packed.read_bytes()))
    return 0
