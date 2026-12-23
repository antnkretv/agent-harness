"""ah init: sets up the project, then does what ah doctor does."""

import sys
from collections.abc import Sequence

from ..api.types import Finding
from ..config import current
from ..install import setup
from ..install.doctor import check_all
from ..messages import msg
from ..refusal import INVALID, Refusal
from ..registry.declarations import Registry, running
from .console.output import print_check, print_findings
from .console.usage import Invocation


def run(invocation: Invocation) -> int:
    project = current.project()
    answers = _answers(invocation.values.get("answer", []))
    findings: list[Finding] = []
    if not project.lock_file.exists():
        findings = setup.set_up(project, Registry(running(), project.ah), answers, _prompt)
        print(msg("release_pinned", running().dir.name))
    elif answers:
        raise Refusal(INVALID, msg("init_done"))
    return max(print_findings(findings), print_check(check_all(current.load())))


def _answers(pairs: Sequence[str]) -> dict[str, str]:
    """Parses <question>=<answer> arguments."""
    answers = {}
    for pair in pairs:
        key, equals, value = pair.partition("=")
        if not equals or not key:
            raise Refusal(INVALID, msg("answer_form", pair))
        answers[key] = value
    return answers


def _prompt(text: str, options: Sequence[str], default: str | None) -> str | None:
    """Asks a person in the terminal; None without a terminal or an answer."""
    if not sys.stdin.isatty():
        return None
    hint = f" ({', '.join(options)})" if options else ""
    print(f"{text}{hint}{f' [{default}]' if default is not None else ''}: ", end="", file=sys.stderr, flush=True)
    return sys.stdin.readline().strip() or None
