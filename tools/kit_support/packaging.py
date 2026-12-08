from __future__ import annotations

import argparse
import shutil
import sys
import tempfile
from pathlib import Path

from installer.archive import archive, pack_kit
from installer.catalog import SOURCE_KEYS
from installer.documents import json_text
from installer.resources import DOCS_TOKEN, KIT_MANIFEST, Refusal, docs_url, sha256, tracked_meta

from .composition import composition
from .context import KIT, SHIPPED, manifest, msg
from .install_scripts import write_scripts
from .source import tree_files


def shipped_manifest(kit: dict, folder: Path) -> dict:
    """Состав собранного комплекта: digest - по файлам, какими они легли в архив."""
    tree = {path.relative_to(folder).as_posix(): sha256(path.read_bytes())
            for path in sorted(folder.rglob("*")) if path.is_file() and path.relative_to(folder).as_posix() != KIT_MANIFEST}
    shipped = {key: value for key, value in kit.items() if key not in ("files", *SOURCE_KEYS)}
    shipped["files"] = dict(sorted(kit["files"].items()))
    shipped["digest"] = sha256(json_text({"manifest": shipped, "tree": tree}).encode("utf-8"))
    return shipped


def stage(kit: dict, out: Path) -> Path:
    """Каталог полного комплекта."""
    name = f"{kit['name']}-{kit['version']}"
    folder = out / name
    if folder.exists():
        shutil.rmtree(folder)
    folder.mkdir(parents=True)
    docs, stable = docs_url(kit), docs_url(kit, True)
    for item in SHIPPED:
        ship(item, folder, docs)
    for path in tree_files():
        meta = kit["files"].get(path.removeprefix("payload/"), {}) if path.startswith("payload/") else {}
        ship(path, folder, stable if meta and tracked_meta(meta) else docs)
    (folder / KIT_MANIFEST).write_text(json_text(shipped_manifest(kit, folder)), encoding="utf-8", newline="\n")
    return folder


def build(args: argparse.Namespace) -> int:
    kit = manifest()
    problems = composition(kit)
    if problems:
        print("\n".join(problems))
        return 1
    out = Path(args.out).resolve()
    if args.config:
        # Архив под решения собирается тем же pack, что и у владельца: из каталога полного комплекта.
        with tempfile.TemporaryDirectory() as folder:
            try:
                packed = pack_kit(stage(kit, Path(folder)), Path(args.config).resolve(), out)
            except Refusal as refusal:
                print(refusal, file=sys.stderr)
                return 1
        print(msg("kit_packed", packed, sha256(packed.read_bytes())))
        return 0
    folder = stage(kit, out)
    packed = archive(folder)
    print(msg("kit_built", folder, packed, sha256(packed.read_bytes())))
    for script in write_scripts(kit, out):
        print(msg("kit_built_script", script))
    return 0


def ship(path: str, folder: Path, docs: str) -> None:
    target = folder / path
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy(KIT / path, target)
    data = target.read_bytes()
    linked = data.replace(DOCS_TOKEN.encode(), docs.encode()).replace(b"](docs/reference/", f"]({docs}/".encode())
    if linked != data:
        target.write_bytes(linked)


