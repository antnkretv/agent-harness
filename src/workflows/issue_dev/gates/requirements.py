"""Requirements of a run and what a report tells about them."""

from collections.abc import Iterable, Mapping
from typing import Any

from engine.api.types import Requirement, RequirementReport


def kept(requirements: Iterable[Requirement]) -> list[Requirement]:
    """Returns the requirements a human has neither deferred nor dropped."""
    return [item for item in requirements if item["status"] not in ("deferred", "dropped")]


def told(report: Mapping[str, Any]) -> dict[int, RequirementReport]:
    """Returns what a report tells about the requirements by number."""
    return {item["id"]: item for item in report.get("requirements") or []}
