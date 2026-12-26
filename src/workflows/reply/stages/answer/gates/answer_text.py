"""Gate reply.answer/answer-text: the answer has a text and evidence and changes no files."""

from collections.abc import Iterator
from datetime import datetime
from pathlib import Path

from core.api import Finding, GateResult
from core.api import context as changes
from engine.api import context, journal
from engine.api.types import StepGateInput

from ....messages import msg


def gate(input: StepGateInput) -> GateResult:
    name = input["gate"]
    found: list[Finding] = [{"ruleId": name, "message": {"text": text}} for text in _problems(input)]
    return {"gate": name, "status": "failure", "findings": found} if found else {"gate": name, "status": "success"}


def _problems(input: StepGateInput) -> Iterator[str]:
    given, workdir = input["report"]["data"], Path(context.current()["workdir"])
    if not given["answer"].strip():
        yield msg("answer_empty")
    if not given["evidence"]:
        yield msg("answer_no_evidence")
    for item in given["evidence"]:
        if item["kind"] in ("file", "read") and not (workdir / item["path"]).is_file():
            yield msg("evidence_no_file", item["path"])
    # Входные files - файлы PR, а не рабочей копии.
    began = [event["time"] for event in journal.read(types=["engine/step.started"], step=input["step"])][0]
    yield from (msg("file_changed", path) for path in changes.diff(input["base"]) if _changed(workdir / path) >= datetime.fromisoformat(began).timestamp())


# Файлы, которые человек изменил до запуска, тоже есть в диффе. Об удаленном говорит его каталог.
def _changed(file: Path) -> float:
    """Returns when a file was changed or removed."""
    place = next(path for path in (file, *file.parents) if path.is_symlink() or path.exists())
    return place.lstat().st_mtime
