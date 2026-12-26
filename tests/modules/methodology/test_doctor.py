"""Doctor check methodology/local-writes-git."""

import pytest

from tests.conftest import write_extension

VENDOR = {
    "id": "methodology.vendor", "implements": "methodology", "run": "ext.py", "detect": {"action": "detect"},
    "actions": ["detect"], "procedures": {"plan": {"prompt": "prompts/plan.md"}},
    "capabilities": {"writes": [".vendor/**", "specs/**"]},
}


@pytest.fixture
def vendor(project):
    """Section of the config that connects the methodology of a vendor."""
    directory = project.fake("methodology.vendor")
    write_extension(directory, VENDOR)
    return {"methodology": {"path": str(directory)}}


def findings(project):
    return [line for line in project.ah("doctor").lines() if "methodology/local-writes-git" in line]


@pytest.mark.parametrize("ignored, named", [
    (".vendor/\n", ["specs/**"]),
    (".vendor/\nspecs/\n", []),
])
def test_personal_methodology_that_writes_to_git_is_a_finding(project, vendor, ignored, named):
    project.write(".git/info/exclude", ignored)
    project.local_config(vendor)
    found = findings(project)
    assert [mask for mask in VENDOR["capabilities"]["writes"] if mask in "".join(found)] == named
    assert bool(found) == bool(named)


def test_methodology_of_the_project_may_write_to_git(project, vendor):
    project.config(vendor)
    project.local_config(vendor)
    assert not findings(project)


def test_install_mode_local_has_no_personal_layer(project, vendor):
    project.machine.write_config(vendor)
    assert findings(project)
    project.write(".git/info/exclude", ".ah/\n")
    project.git("rm", "-rq", "--cached", ".ah")
    assert not findings(project)
