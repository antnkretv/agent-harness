"""Linux host next to the project: programs in PATH stand in for ssh, sudo and what the dispatcher runs."""

import json
import shutil
import sys
import textwrap
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from tests.conftest import SRC
from tests.modules.environments.conftest import CALLER, OWN, StandProject

FILES = SRC / "modules/environments/extensions/linux/environments_linux/cli"
KEY = "-----BEGIN KEY-----\nabcdefgh\n-----END KEY-----"
COMMIT = "c" * 40
SETTINGS = {
    "units": ["docker"],
    "docker": True,
    "kubernetes": {"command": ["kubectl", "--kubeconfig", "/etc/kube"], "namespaces": ["app", "jobs"]},
}

# sshd исполняет принудительную команду, а просьбу клиента отдает ей переменной. Хост без нее отдает просьбу оболочке.
SSH = '''\
    import json, os, subprocess, sys
    from pathlib import Path
    host, args = Path(HOST), sys.argv[1:]
    options, (name, *command) = args[:args.index("--")], args[args.index("--") + 1:]
    key = Path(options[options.index("-i") + 1]) if "-i" in options else None
    with (host / "ssh.jsonl").open("a") as log:
        log.write(json.dumps({"host": name, "options": options, "path": str(key), "key": key and key.read_text(),
                              "mode": key and key.stat().st_mode & 0o777}) + "\\n")
    if name == "down.example.com":
        sys.exit("ssh: connect to host down.example.com port 22: Connection refused")
    print("a warning of ssh", file=sys.stderr, flush=True)
    asked = " ".join(command)
    forced = ["sh", "-c", asked] if name == "open.example.com" else [str(host / "entry.sh")]
    sys.exit(subprocess.run(forced, env={**os.environ, "SSH_ORIGINAL_COMMAND": asked}).returncode)
'''
SUDO = '''\
    import os, sys
    from pathlib import Path
    if (Path(HOST) / "no-sudo").exists():
        sys.exit("sudo: a password is required")
    assert sys.argv[1] == "-n"
    os.execv(sys.argv[2], sys.argv[2:])
'''
PROGRAM = '''\
    import json, sys, time
    from pathlib import Path
    host, name = Path(HOST), Path(sys.argv[0]).name
    with (host / "commands.jsonl").open("a") as log:
        log.write(json.dumps([name, *sys.argv[1:]]) + "\\n")
    if (host / f"{name}.broken").exists():
        sys.exit(f"{name} is broken")
    if (host / f"{name}.hangs").exists():
        time.sleep(100)
    answer = host / f"{name}.out"
    print(answer.read_text() if answer.exists() else f"{name} says", end="")
    sys.exit(3 if name == "systemctl" else 0)
'''


@dataclass
class Host:
    """Host with the files its owner installs."""

    root: Path
    project: StandProject

    def settings(self, **settings: Any) -> None:
        (self.root / "stand.json").write_text(json.dumps(settings), encoding="utf-8")

    def answer(self, program: str, text: str) -> None:
        (self.root / f"{program}.out").write_text(text, encoding="utf-8")

    def breaks(self, program: str) -> None:
        (self.root / f"{program}.broken").touch()

    def hangs(self, program: str) -> None:
        (self.root / f"{program}.hangs").touch()

    def commands(self) -> list[list[str]]:
        """Commands the dispatcher has run."""
        return self._log("commands")

    def connections(self) -> list[dict[str, Any]]:
        return self._log("ssh")

    def repository(self, files: dict[str, bytes]) -> str:
        """Writes a snapshot the way git archive does."""
        path = self.root / "repository.zip"
        with zipfile.ZipFile(path, "w") as archive:
            archive.comment = COMMIT.encode()
            for name, content in files.items():
                archive.writestr(name, content)
        return str(path)

    def read(self, tool: str, name: str = "demo", **args: str) -> Any:
        """Output of environments.exec."""
        return self.project.done("exec", name=name, tool=tool, args=args)

    def _log(self, name: str) -> list[Any]:
        log = self.root / f"{name}.jsonl"
        return [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()] if log.exists() else []


def environment(host: str = "demo.example.com", **settings: Any) -> dict[str, Any]:
    return {"use": "linux", "host": host, "user": "reader", **settings}


@pytest.fixture
def host(stand: StandProject, monkeypatch: pytest.MonkeyPatch) -> Host:
    root = stand.root.parent / "host"
    shutil.copytree(FILES, root)
    for name in ("entry.sh", "dispatcher.py"):
        (root / name).chmod(0o755)
    stand.machine.env()   # создает каталог программ
    for name, code in {"ssh": SSH, "sudo": SUDO, **dict.fromkeys(("uptime", "free", "df", "systemctl", "docker", "kubectl"), PROGRAM)}.items():
        program = stand.machine.home / "bin" / name
        program.write_text(f"#!{sys.executable}\n" + textwrap.dedent(code).replace("HOST", repr(str(root)), 1), encoding="utf-8")
        program.chmod(0o755)
    stand.machine.write_config({"secrets": {"AH_SSH_KEY": KEY}})
    stand.manifest(CALLER, requires=[*OWN, "environments.exec"])
    stand.config({"environments": {"demo": environment()}})
    found = Host(root, stand)
    found.settings(**SETTINGS)
    return found
