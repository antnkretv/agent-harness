"""Public core API for modules and extensions."""

# Границы импорта проверяет тест комплекта.

from . import cli, config, context, gates, journal, process, types
from .protocol import call
from .types import (
    ActionContext, ActionRequest, ActionResult, EmittedEvent, FileWrite, Finding, GateResult, InitIn, InitOut,
    InstallMode, Question, Severity, SyncIn, SyncOut, SyncRecord,
)

__all__ = [
    "cli", "config", "context", "gates", "journal", "process", "types",
    "ActionContext", "ActionRequest", "ActionResult", "EmittedEvent", "FileWrite", "InitIn", "InitOut", "Question",
    "SyncIn", "SyncOut", "SyncRecord", "call",
    "Finding", "GateResult", "InstallMode", "Severity",
]
