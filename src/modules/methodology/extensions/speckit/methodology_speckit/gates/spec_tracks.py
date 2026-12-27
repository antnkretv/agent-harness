"""Gate methodology.speckit/spec-tracks: paths of tracks lead to tracks that exist."""

import re
from collections.abc import Iterator

from core.api import Finding, GateResult, context
from core.api.types import GateInput

from .. import top
from ..messages import msg

# Номер трека - 001 или 20261130-180905, как его дает Spec Kit.
_TRACK = re.compile(r"(?:(?<![\w./-])|(?<=\.\./))specs/(\d{3,}-[a-z0-9-]+)")
_SCANNED = (".md", ".py", ".sh", ".json", ".yml", ".yaml", ".cs", ".ts", ".tsx", ".js", ".mjs", ".txt")


def gate(input: GateInput) -> GateResult:
    found = list(_findings(input["gate"]))
    return {"gate": input["gate"], "status": "failure", "findings": found} if found else {"gate": input["gate"], "status": "success"}


def _findings(gate: str) -> Iterator[Finding]:
    root = top()
    for path in context.files(["**"]):
        # Скиллы Spec Kit приводят пути треков примером.
        if not path.endswith(_SCANNED) or "/skills/speckit-" in path:
            continue
        try:
            lines = (root / path).read_text(encoding="utf-8").splitlines()
        except (OSError, UnicodeDecodeError):
            continue
        seen: set[str] = set()
        for number, line in enumerate(lines, 1):
            for track in _TRACK.findall(line):
                if track not in seen and not (root / "specs" / track).is_dir():
                    yield {"ruleId": gate, "message": {"text": msg("track_gone", track)}, "locations": [
                        {"physicalLocation": {"artifactLocation": {"uri": path}, "region": {"startLine": number}}}]}
                seen.add(track)
