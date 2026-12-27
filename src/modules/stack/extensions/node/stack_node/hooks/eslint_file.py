"""Fixes an edited file by ESLint and tells the agent what is left."""

from pathlib import Path

from core.api.types import ApiError
from engine.api.types import HookIn, HookOut, RunView

from ..messages import msg
from ..repo.files import folder, root
from ..tools import eslint

_SOURCES = (".ts", ".tsx", ".mts", ".cts", ".js", ".jsx", ".mjs", ".cjs")


def rule(event: HookIn, run: RunView | None) -> HookOut | None:
    if event["event"] != "tool.after" or event["tool"] != "edit" or not str(event["input"].get("path", "")).endswith(_SOURCES):
        return None
    top = root()
    file = (top / event["input"]["path"]).resolve()
    if not file.is_file() or not file.is_relative_to(top):
        return None
    config = eslint.config(folder(file.relative_to(top).as_posix()))
    program = eslint.program(folder(config)) if config else None
    if config is None or program is None:
        return None
    done = eslint.run(program, folder(config), "--fix", "--no-warn-ignored", str(file))
    if done["exitCode"] == 0:
        return None
    text = msg("node_edit", Path(event["input"]["path"]).name, done["output"].strip())
    if done["exitCode"] != 1:
        raise ApiError(text)
    return {"decision": "context", "context": text}
