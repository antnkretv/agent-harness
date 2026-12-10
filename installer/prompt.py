from __future__ import annotations

import importlib
import json
import os
import shutil
import subprocess
import sys
from contextlib import suppress
from pathlib import Path

from .configure import settle
from .lock_install import loader
from .questions import Question, value_text
from .resources import HERE, KIT_MANIFEST, NONE, PROJECT, Refusal, msg, say

REQUIREMENTS = HERE / "installer" / "requirements.txt"


def terminal() -> bool:
    return sys.stdin.isatty() and sys.stdout.isatty()


def questionary():
    folder = loader().home_of(json.loads((HERE / KIT_MANIFEST).read_text(encoding="utf-8"))).parent / "deps"
    if not folder.is_dir():
        fresh = folder.with_name(f"{folder.name}.{os.getpid()}.tmp")
        shutil.rmtree(fresh, ignore_errors=True)
        folder.parent.mkdir(parents=True, exist_ok=True)
        say("prompt_installing", folder)
        done = subprocess.run([sys.executable, "-m", "pip", "install", "--quiet", "--disable-pip-version-check",
                               "--no-deps", "--only-binary", ":all:", "--require-hashes", "--target", str(fresh),
                               "-r", str(REQUIREMENTS)], capture_output=True, text=True, encoding="utf-8", errors="replace")
        if done.returncode:
            shutil.rmtree(fresh, ignore_errors=True)
            raise Refusal(msg("prompt_pip", REQUIREMENTS, (done.stderr or done.stdout).strip()[-2000:]))
        try:
            fresh.rename(folder)
        except OSError:
            shutil.rmtree(fresh, ignore_errors=True)
    if str(folder) not in sys.path:
        sys.path.insert(0, str(folder))
    return importlib.import_module("questionary")


def picked(question: Question, value):
    if question.kind == "multi" and value == [] and any(entry["value"] == NONE for entry in question.options):
        return [NONE]
    return value


def validator(question: Question):
    def check(value) -> bool | str:
        try:
            question.parse(picked(question, value))
        except ValueError as error:
            return str(error)
        return True
    return check


def asked(library, question: Question):
    kinds = {"single": msg("kind_single"), "multi": msg("kind_multi"), "text": msg("kind_text"), "yesno": msg("kind_yesno")}
    text = f"{question.text} ({kinds[question.kind]})"
    if question.kind in ("single", "yesno"):
        values = [entry["value"] for entry in question.options]
        choices = [library.Choice(entry["label"], value=entry["value"]) for entry in question.options]
        default = question.default if question.default in values else None
        return library.select(text, choices=choices, default=default, instruction=" ").unsafe_ask()
    if question.kind == "multi":
        chosen = set(question.default if isinstance(question.default, list) else [question.default]) - {NONE}
        while True:
            choices = [library.Choice(entry["label"], value=entry["value"], checked=entry["value"] in chosen)
                       for entry in question.options]
            value = picked(question, library.checkbox(text, choices=choices, instruction=" ").unsafe_ask())
            if (problem := validator(question)(value)) is True:
                return value
            print(problem, flush=True)
            chosen = set(value)
    return library.text(text, default=value_text(question.default), validate=validator(question)).unsafe_ask()


def rollback(root: Path):
    manifest = root / PROJECT
    kept = manifest.read_bytes() if manifest.is_file() else None
    folders = [folder for folder in manifest.parents if folder != root and root in folder.parents and not folder.exists()]

    def restore() -> None:
        if kept is None:
            manifest.unlink(missing_ok=True)
        else:
            manifest.write_bytes(kept)
        for folder in folders:
            with suppress(OSError):
                folder.rmdir()
    return restore


def answered(root: Path, change: bool = False, scripted: dict | None = None) -> list[str]:
    library, alone = None, not terminal()
    command = "change" if change else os.environ.get("AGENT_HARNESS_COMMAND") or "init"

    def refused(pending: Question | None = None) -> Refusal:
        if pending is None:
            return Refusal(msg("prompt_terminal", command))
        values = ", ".join(str(entry["value"]) for entry in pending.options) or "-"
        return Refusal(msg("prompt_unanswered", command, pending.id, pending.text, values, value_text(pending.default) or "-",
                           pending.id))
    given, first, state = dict(scripted or {}), True, {}
    while True:
        pending, problems = settle(root, given, change and first, state)
        first = False
        if pending is None:
            return problems
        if alone:
            raise refused(pending)
        library = library or questionary()
        try:
            given = {pending.id: asked(library, pending)}
        except KeyboardInterrupt:
            raise Refusal(msg("prompt_aborted", PROJECT)) from None
        except Exception as error:
            if type(error).__name__ == "NoConsoleScreenBufferError":
                raise refused() from None
            raise
