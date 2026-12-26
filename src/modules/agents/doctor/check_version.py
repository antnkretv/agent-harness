"""CLI of every enabled agent has a supported version."""

import re
from collections.abc import Iterator

from core.api import Finding, config, process
from core.api.gates import NOT_STARTED

from ..gates.result import finding
from ..messages import msg


# В IDE агент работает и без CLI, поэтому его отсутствие - не находка.
def check() -> Iterator[Finding]:
    """Names a CLI older than its extension supports."""
    for agent, declared in config.extensions("agents").items():
        if "versions" not in declared:
            continue
        supported = re.fullmatch(r">=(\d+(?:\.\d+)*)", declared["versions"])
        if supported is None:
            yield finding("agents/version", msg("versions_unclear", agent, declared["versions"]))
            continue
        done = process.run([declared["capabilities"]["cli"], "--version"])
        if done["exitCode"] in NOT_STARTED:
            continue
        found = re.search(r"\d+(?:\.\d+)+", done["output"])
        if found is None or _numbers(found[0]) < _numbers(supported[1]):
            yield finding("agents/version", msg("agent_version", agent, found[0] if found else done["output"].strip(), declared["versions"]))


def _numbers(version: str) -> tuple[int, ...]:
    return tuple(map(int, version.split(".")))
