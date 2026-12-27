"""Codex version is supported."""

import re
from collections.abc import Iterator

from core.api import Finding, config, process
from core.api.gates import NOT_STARTED

from ..messages import msg


# В IDE агент работает и без CLI, поэтому его отсутствие - не находка.
def check() -> Iterator[Finding]:
    """Names a version of the CLI older than the supported one."""
    declared = config.extensions("agents")["agents.codex"]
    cli, supported = declared["capabilities"]["cli"], declared["versions"]
    done = process.run([cli, "--version"])
    if done["exitCode"] in NOT_STARTED:
        return
    found = re.search(r"\d+(?:\.\d+)+", done["output"])
    if found is None or _numbers(found[0]) < _numbers(supported.removeprefix(">=")):
        text = msg("codex_version", cli, found[0] if found else done["output"].strip(), supported)
        yield {"ruleId": "agents.codex/version", "message": {"text": text}}


def _numbers(version: str) -> tuple[int, ...]:
    return tuple(map(int, version.split(".")))
