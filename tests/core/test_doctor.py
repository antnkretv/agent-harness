"""The exit code of ah doctor and ah init by the levels of findings."""

import pytest

from tests.core.conftest import write_files

CHECK = """\
def check():
    for level in {levels!r}:
        found = {{"ruleId": "hub/level", "message": {{"text": f"level {{level}}"}}}}
        yield {{**found, "level": level}} if level else found
"""


@pytest.mark.parametrize("command", ["doctor", "init"])
@pytest.mark.parametrize("levels, code", [
    (["note", "none"], 0), (["warning"], 1), (["error"], 1), ([None], 1), (["note", "error"], 1),
])
def test_only_advice_keeps_the_exit_code(project, cached, command, levels, code):
    write_files(cached / "modules" / "hub", {"doctor/level.py": CHECK.format(levels=levels)})
    result = project.ah(command)
    assert result.lines() == [f"hub/level: level {level}" for level in levels]
    assert result.code == code
