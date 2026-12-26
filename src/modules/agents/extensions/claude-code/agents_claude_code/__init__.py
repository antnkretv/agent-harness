"""Code of the extension agents.claude-code."""

from .actions.hook import parse_hook, render_hook
from .actions.permissions import permissions
from .actions.run import run
from .actions.transcript import transcript

__all__ = ["parse_hook", "permissions", "render_hook", "run", "transcript"]
