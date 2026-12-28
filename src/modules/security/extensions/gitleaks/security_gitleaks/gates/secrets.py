"""Gate security.gitleaks/secrets: no secrets in the branch history and in the working tree."""

import os
import tempfile
from collections.abc import Sequence
from pathlib import Path

from core.api import Finding, GateResult, config, gates, process, secrets
from core.api.types import ApiError, GateInput

from ..messages import msg


def gate(input: GateInput) -> GateResult:
    name = input["gate"]
    root = Path(_run(["git", "rev-parse", "--show-toplevel"], Path.cwd()).strip())
    findings = _scan(name, root, "git", f"--log-opts={input['base']}..HEAD")
    ignored = _ignored(root)
    findings += [finding for finding in _scan(name, root, "dir") if not _place(finding).startswith(ignored)]
    return {"gate": name, "status": "failure", "findings": findings} if findings else {"gate": name, "status": "success"}


# Свой конфиг машины не должен менять правила проекта, поэтому переменные gitleaks пустые.
def _run(command: Sequence[str], root: Path) -> str:
    """Returns the output of a command that did not fail."""
    env = {**os.environ, "NO_COLOR": "1", "GITLEAKS_CONFIG": "", "GITLEAKS_CONFIG_TOML": ""}
    done = process.run(command, cwd=str(root), env=env)
    if done["exitCode"] == 127 and command[0] == "gitleaks":
        raise ApiError(msg("gitleaks_not_started"))
    if done["exitCode"]:
        raise ApiError(msg("gitleaks_failed", " ".join(command[:2]), done["exitCode"], _tail(done["output"])))
    return done["output"]


# Если отказал git внутри gitleaks, код выхода 0 и отчет пустой, а причина только в журнале уровня error.
def _scan(gate: str, root: Path, kind: str, *options: str) -> list[Finding]:
    """Returns secrets that gitleaks finds."""
    chosen = config.settings("security.gitleaks").get("config")
    with tempfile.TemporaryDirectory() as temp:
        report = Path(temp) / "report.sarif"
        output = _run(["gitleaks", kind, ".", *options, *([f"--config={chosen}"] if chosen else []), "--redact=100",
                       "--no-banner", "--log-level=error", "--exit-code=0", "--report-format=sarif",
                       f"--report-path={report}"], root)
        if output.strip():
            raise ApiError(msg("gitleaks_error", kind, _tail(output)))
        result = gates.parse(gate, "sarif", report.read_text(encoding="utf-8"), 0)
    if result["status"] == "error":
        raise ApiError(result["cause"])
    return result["findings"] if result["status"] == "failure" else []


# gitleaks dir не учитывает .gitignore, а .git пропускает только с правилами по умолчанию. Свой конфиг с пропуском поверх
# конфига проекта не годится: через extend gitleaks теряет часть его правил и исключений.
def _ignored(root: Path) -> tuple[str, ...]:
    """Returns places of .git and of files ignored by git, a slash at the end of each."""
    listed = _run(["git", "ls-files", "--others", "--ignored", "--exclude-standard", "--directory", "-z"], root)
    return tuple(f"{name.rstrip('/')}/" for name in (".git", *listed.split("\0")) if name)


def _place(finding: Finding) -> str:
    """Returns the file of a finding with a slash at the end."""
    return f"{finding['locations'][0]['physicalLocation']['artifactLocation']['uri']}/"


# Обрезанный секрет маска не узнает, поэтому она идет первой.
def _tail(output: str) -> str:
    """Returns the end of an output with secrets masked."""
    return secrets.mask(output).strip()[-2000:]
