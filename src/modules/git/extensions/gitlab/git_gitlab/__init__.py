"""Code of the extension git.gitlab."""

from .actions.changes import close_change, get_change, label, mark_ready, merge, open_change, set_base
from .actions.repository import create_branch, create_tag, file_url, init, write_file
from .actions.talk import comment, get_review, reply_thread, resolve_thread, submit_review

__all__ = [
    "close_change", "comment", "create_branch", "create_tag", "file_url", "get_change", "get_review", "init", "label",
    "mark_ready", "merge", "open_change", "reply_thread", "resolve_thread", "set_base", "submit_review", "write_file",
]
