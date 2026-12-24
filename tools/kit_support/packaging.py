from __future__ import annotations

import argparse
import posixpath
import re
import shutil
import tarfile
import tempfile
from pathlib import Path

from installer.archive import archive, fresh_folder, own_version, pack_kit
from installer.catalog import SOURCE_KEYS
from installer.documents import json_text
from installer.resources import DOCS_TOKEN, DOCS_URL_TOKEN, KIT_MANIFEST, Refusal, docs_url, kit_paths, sha256, tracked_meta

from .composition import composition
from .context import KIT, SHIPPED, manifest, msg
from .install_scripts import write_scripts
from .source import tree_files


REFERENCE, REFERENCE_PLACE = "docs/reference", ".harness/reference"
REFERENCE_LINK = re.compile(r"(\]\(<?)([^)\s>#]+)")


def reference_files() -> list[str]:
    return sorted(path.relative_to(KIT).as_posix() for path in (KIT / REFERENCE).rglob("*") if path.is_file())


def reference_text(path: str, text: str, kit: dict) -> str:
    folder = posixpath.dirname(path)

    def linked(found: re.Match) -> str:
        target = found.group(2)
        if re.match(r"[a-z][a-z0-9+.-]*:", target):
            return found.group(0)
        resolved = posixpath.normpath(posixpath.join(folder, target))
        if resolved == REFERENCE or resolved.startswith(REFERENCE + "/"):
            return found.group(0)
        return found.group(1) + f"{kit['repository']}/blob/v{kit['version']}/{resolved}"

    return REFERENCE_LINK.sub(linked, text)


def local_docs(path: str) -> str:
    if path.startswith("payload/"):
        own = path.removeprefix("payload/")
        local = kit_paths().kit_path(REFERENCE_PLACE + "/")
        if own.endswith((".md", ".mdc")):
            return posixpath.relpath(local, posixpath.dirname(kit_paths().visible_path(own)))
        return local.rstrip("/")
    return posixpath.relpath("payload/" + REFERENCE_PLACE, posixpath.dirname(path))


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
    fresh_folder(folder)
    docs, stable = docs_url(kit), docs_url(kit, True)
    for item in SHIPPED:
        ship(item, folder, docs, docs)
    for path in tree_files():
        meta = kit["files"].get(path.removeprefix("payload/"), {}) if path.startswith("payload/") else {}
        tracked = path.startswith("fragments/") or bool(meta) and tracked_meta(meta)
        ship(path, folder, stable if tracked else local_docs(path), docs)
    files = dict(kit["files"])
    for path in reference_files():
        placed = REFERENCE_PLACE + path.removeprefix(REFERENCE)
        target = folder / "payload" / placed
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(reference_text(path, (KIT / path).read_text(encoding="utf-8"), kit), encoding="utf-8", newline="\n")
        files[placed] = {"role": "managed", "module": "core"}
    (folder / KIT_MANIFEST).write_text(json_text(shipped_manifest({**kit, "files": files}, folder)), encoding="utf-8", newline="\n")
    return folder


def archived_files(packed: Path) -> int:
    with tarfile.open(packed) as tar:
        return sum(member.isfile() for member in tar)


def build(args: argparse.Namespace) -> int:
    kit = manifest()
    problems = composition(kit)
    if problems:
        print("\n".join(problems))
        return 1
    out = Path(args.out).resolve()
    blocking = next((path for path in (out, *out.parents) if path.exists() and not path.is_dir()), None)
    if blocking:
        raise Refusal(msg("kit_out_blocked", args.out, blocking))
    if args.config:
        # Архив под решения собирается тем же pack, что и у владельца: из каталога полного комплекта.
        with tempfile.TemporaryDirectory() as folder:
            packed = pack_kit(stage(kit, Path(folder)), Path(args.config).resolve(), out)
        scripts = []
    else:
        packed = archive(stage(kit, out))
        scripts = write_scripts(kit, out)
    report(kit, packed, archived_files(packed), scripts)
    return 0


def report(kit: dict, packed: Path, files: int, scripts: list[Path]) -> None:
    out, here = packed.parent, Path.cwd()
    shown = out.relative_to(here) if here in out.parents else out
    print(msg("kit_built", kit["name"], kit["version"], shown))
    print(msg("kit_built_archive", packed.name))
    print(msg("kit_built_sha", sha256(packed.read_bytes())))
    print(msg("kit_built_files", files))
    print(msg("kit_built_folder", packed.name.removesuffix(".tar.gz")))
    if scripts:
        print(msg("kit_built_scripts", ", ".join(script.name for script in scripts)))
    others = sorted(path.name for path in out.glob(f"{kit['name']}-[0-9]*.tar.gz") if not own_version(kit, path.name))
    if others:
        print(f"Там же лежат архивы других версий: {', '.join(others)}")


def ship(path: str, folder: Path, docs: str, published: str) -> None:
    target = folder / path
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy(KIT / path, target)
    data = target.read_bytes()
    linked = data.replace(DOCS_TOKEN.encode(), docs.encode()).replace(DOCS_URL_TOKEN.encode(), published.encode())
    linked = linked.replace(b"](docs/reference/", f"]({docs}/".encode())
    if linked != data:
        target.write_bytes(linked)


