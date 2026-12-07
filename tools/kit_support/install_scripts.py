from __future__ import annotations

import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from .context import KIT, msg

SCRIPTS = ("install.sh", "install.ps1")
POWERSHELL = "install.ps1"
QUOTED = re.compile(r'"(?:[^"`\n]|`.)*"')
ESCAPE = re.compile(r"\$\(\[char\]0x([0-9A-F]{4})\)")


def escaped(text: str) -> str:
    # irm | iex в Windows PowerShell 5.1 читает ассет как Latin-1, а файл без BOM - в ANSI. Подвыражение
    # [char] работает только в строке с двойными кавычками, поэтому русский текст в исходнике - только в них.
    return "".join(char if ord(char) < 128 else f"$([char]0x{ord(char):04X})" for char in text)


def substituted(kit: dict, name: str) -> str:
    text = (KIT / "installer" / name).read_text(encoding="utf-8")
    for token, value in (("__NAME__", kit["name"]), ("__VERSION__", kit["version"]), ("__REPOSITORY__", kit["repository"])):
        text = text.replace(token, value)
    return text


def release_script(kit: dict, name: str) -> bytes:
    text = substituted(kit, name)
    return (escaped(text) if name == POWERSHELL else text).encode("utf-8")


def write_scripts(kit: dict, out: Path) -> list[Path]:
    written = []
    for name in SCRIPTS:
        target = out / name
        target.write_bytes(release_script(kit, name))
        written.append(target)
    return written


def script_problems(kit: dict) -> list[str]:
    source = (KIT / "installer" / POWERSHELL).read_text(encoding="utf-8")
    problems = []
    for number, line in enumerate(source.splitlines(), 1):
        outside = QUOTED.sub("", line)
        if any(ord(char) >= 128 for char in outside):
            problems.append(msg("kit_ps1_outside_quotes", POWERSHELL, number))
        if any(ord(char) > 0xFFFF for char in line):
            problems.append(msg("kit_ps1_wide_char", POWERSHELL, number))
    built = release_script(kit, POWERSHELL)
    if not built.isascii():
        problems.append(msg("kit_ps1_not_ascii", POWERSHELL))
    elif ESCAPE.sub(lambda found: chr(int(found.group(1), 16)), built.decode("ascii")) != substituted(kit, POWERSHELL):
        problems.append(msg("kit_ps1_round_trip", POWERSHELL))
    return problems + powershell_problems(kit)


def powershell_problems(kit: dict) -> list[str]:
    shell = shutil.which("pwsh")
    if not shell:
        return []
    expected = re.search(r"if \(-not \$root\) \{ throw \"([^\"]+)\" \}",
                         (KIT / "installer" / POWERSHELL).read_text(encoding="utf-8")).group(1)
    with tempfile.TemporaryDirectory() as folder:
        script = Path(folder) / POWERSHELL
        script.write_bytes(release_script(kit, POWERSHELL))
        runs = [[shell, "-NoProfile", "-File", str(script)],
                [shell, "-NoProfile", "-Command", "[IO.File]::ReadAllText('%s', [Text.Encoding]::GetEncoding('iso-8859-1')) | "
                 "Invoke-Expression" % script]]
        for command in runs:
            done = subprocess.run(command, cwd=folder, capture_output=True, text=True, encoding="utf-8", check=False)
            if expected not in done.stdout + done.stderr:
                return [msg("kit_ps1_run", POWERSHELL, " ".join(command[2:4]), (done.stdout + done.stderr).strip()[-300:])]
    return []
