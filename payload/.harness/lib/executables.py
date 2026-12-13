from __future__ import annotations

import os
import shutil
import sys


def bash(*, path: str | None = None) -> str:
    git_exe = shutil.which("git", path=path) if os.name == "nt" else None
    if git_exe:
        directory = os.path.dirname(git_exe)
        for relative in ("bash.exe", "../bin/bash.exe", "../../bin/bash.exe"):
            candidate = os.path.normpath(os.path.join(directory, relative))
            if os.path.isfile(candidate):
                return candidate
    return shutil.which("bash", path=path) or "bash"


def tool_path() -> str:
    homes = ("~/.local/bin", os.environ.get("DOTNET_ROOT", ""), os.environ.get("DOTNET_INSTALL_DIR") or "~/.dotnet")
    return os.pathsep.join([os.environ.get("PATH", ""), *(os.path.expanduser(home) for home in homes if home)])


def executable(program: str, *, path: str | None = None) -> str:
    if program == "bash":
        return bash(path=path)
    if program == "python3":
        return sys.executable
    return shutil.which(program, path=path) or program
