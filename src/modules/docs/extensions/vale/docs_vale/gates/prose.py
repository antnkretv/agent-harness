"""Gate docs.vale/prose: Vale checks documents and values of text registries."""

import json
import shutil
import tempfile
from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import Any, Literal

from core.api import Finding, GateResult, config, process
from core.api.types import ApiError, GateInput

from ..messages import msg
from ..text import glossary, registry

_PACKS = Path(__file__).parents[1] / "packs"
# С этим началом шапка документа для Vale - текст.
_GUARD = "<!-- -->\n\n"
_Level = Literal["note", "warning", "error"]
_LEVELS: dict[str, _Level] = {"suggestion": "note", "warning": "warning", "error": "error"}


# Документ и каждое значение реестра идут в Vale файлом временного каталога, имя файла - номер места в проекте.
def gate(input: GateInput) -> GateResult:
    name, root = input["gate"], _root()
    findings: list[Finding] = []
    places: list[tuple[str, int]] = []
    with tempfile.TemporaryDirectory() as directory:
        texts = Path(directory) / "texts"
        texts.mkdir()
        _configure(Path(directory), root)
        for path in input["files"]:
            if not (root / path).is_file():
                continue
            is_document = path.endswith(".md")
            if not is_document and not path.endswith((".env", ".json")):
                continue
            try:
                text = (root / path).read_text(encoding="utf-8-sig")
                entries = [(0, text)] if is_document else registry.entries(path, text)
            except ValueError as error:
                findings.append(_finding(name, path, 1, "error", msg("vale_unreadable", error)))
                continue
            for line, value in entries:
                (texts / f"{len(places)}{'.md' if is_document else '.txt'}").write_text(value, encoding="utf-8")
                places.append((path, line))
        for number, line, alert in _alerts(Path(directory), texts) if places else ():
            path, start = places[number]
            findings.append(_finding(name, path, start or line, _LEVELS[alert["Severity"]], alert["Message"]))
    # Совет - не отказ, а у success места для находок нет.
    if all(finding.get("level") == "note" for finding in findings):
        return {"gate": name, "status": "success"}
    return {"gate": name, "status": "failure", "findings": findings}


def _root() -> Path:
    """Returns the root of the working copy."""
    here = Path.cwd()
    return next(place for place in (here, *here.parents) if (place / ".git").exists())


def _configure(directory: Path, root: Path) -> None:
    """Writes the config of Vale with styles of the language packs and of the glossary."""
    settings = config.settings("docs.vale")
    styles = directory / "styles"
    styles.mkdir()
    known = sorted(path.name for path in _PACKS.iterdir())
    for pack in settings["packs"]:
        if pack not in known:
            raise ApiError(msg("vale_pack_unknown", pack, ", ".join(known)))
        shutil.copytree(_PACKS / pack, styles, dirs_exist_ok=True)
    if table := settings.get("glossary"):
        try:
            text = (root / table).read_text(encoding="utf-8")
        except (OSError, ValueError) as error:
            raise ApiError(f"{table}: {error}") from None
        (styles / "Glossary").mkdir()
        (styles / "Glossary" / "Terms.yml").write_text(glossary.rule(table, text), encoding="utf-8")
    names = ", ".join(sorted(path.name for path in styles.iterdir()))
    (directory / "vale.ini").write_text(
        f"StylesPath = styles\nMinAlertLevel = suggestion\n\n[*]\nBasedOnStyles = {names}\n", encoding="utf-8")


def _finding(gate: str, path: str, line: int, level: _Level, text: str) -> Finding:
    return {"ruleId": gate, "level": level, "message": {"text": text},
            "locations": [{"physicalLocation": {"artifactLocation": {"uri": path}, "region": {"startLine": line}}}]}


# На шапке, которая не YAML, Vale бросает проверку всех файлов и называет один. Такую шапку он затем читает как текст.
def _alerts(directory: Path, texts: Path) -> Iterator[tuple[int, int, Mapping[str, Any]]]:
    """Runs Vale and iterates over its alerts with numbers of their files and lines."""
    guarded: set[Path] = set()
    while True:
        done = process.run(["vale", "--no-global", f"--config={directory / 'vale.ini'}", "--output=JSON", str(texts)])
        if done["exitCode"] == 127:
            raise ApiError(msg("vale_not_started"))
        try:
            report = json.loads(done["output"])
        except ValueError:
            report = None
        if done["exitCode"] in (0, 1) and report is not None:
            break
        broken = texts / Path((report or {}).get("Path", "")).name
        if broken.suffix != ".md" or broken in guarded or not broken.is_file():
            raise ApiError(msg("vale_crashed", done["exitCode"], done["output"].strip()))
        broken.write_text(_GUARD + broken.read_text(encoding="utf-8"), encoding="utf-8")
        guarded.add(broken)
    for file, alerts in sorted(report.items(), key=lambda item: int(Path(item[0]).stem)):
        shift = _GUARD.count("\n") if texts / Path(file).name in guarded else 0
        yield from ((int(Path(file).stem), alert["Line"] - shift, alert) for alert in alerts)
