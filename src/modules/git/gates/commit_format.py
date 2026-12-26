"""Gate git/commit-format: commits of a PR keep to the templates and the limits."""

import re
from collections.abc import Iterable, Iterator

from core.api import Finding, GateResult
from core.api.types import GateInput

from ..messages import msg
from ..repo import history, local, message, refs
from .result import finding, result

_RELEASES = ("release-branch", "hotfix-branch", "back-merge-branch")
_TRAILER = re.compile(r"[A-Za-z][A-Za-z0-9-]*: .*")


def gate(input: GateInput) -> GateResult:
    return result(input["gate"], _findings(input))


def _findings(input: GateInput) -> Iterator[Finding]:
    here, start = local.current(), message.branch_line()
    release = start is not None and _of_release([here] if here else _heads())   # без трейлера свои коммиты не узнать
    for sha, text in history.texts("HEAD", input["base"]):
        if release and not _of_release(message.branches(text, start)):
            continue
        title, _, rest = text.partition("\n")
        for problem in (*message.problems(title, _body(rest)), *_branch(text, here, start)):
            yield finding(input["gate"], msg("commit_wrong", sha[:12], title, problem))


def _of_release(names: Iterable[str]) -> bool:
    """Tells whether one of the branches is a release, a hotfix or a back-merge one."""
    return any(refs.parse("branch", name).get("template") in _RELEASES for name in names)


# Копия задания CI стоит на голове PR или на ее слиянии с базой: там голова - второй родитель.
def _heads() -> list[str]:
    """Returns the branches of origin whose head a detached copy stands on."""
    found = (local.attempt("for-each-ref", "--format=%(refname:lstrip=3)", "--points-at", commit, "refs/remotes/origin")
             for commit in ("HEAD", "HEAD^2"))
    return next((output.split() for ok, output in found if ok and output.strip()), [])


def _body(rest: str) -> str:
    """Returns a message without its title and trailers."""
    paragraphs = re.split(r"\n\s*\n", rest.strip())
    if all(_TRAILER.fullmatch(line) for line in paragraphs[-1].splitlines()):
        paragraphs.pop()
    return "\n\n".join(paragraphs)


# Чужую ветку называет коммит влитого в эту ветку PR. В задании CI ветки у копии нет, поэтому там годится только
# имя по шаблону.
def _branch(text: str, here: str, start: str | None) -> Iterator[str]:
    """Names a commit of no task branch."""
    if start is None:
        return
    names = message.branches(text, start)
    if not names:
        yield msg("trailer_absent", f"{start}{here or '<branch>'}")
    elif not any(message.of_task(name, here) for name in names):
        yield msg("trailer_foreign", ", ".join(sorted(names)))
