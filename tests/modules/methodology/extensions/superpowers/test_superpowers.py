"""Extension methodology.superpowers: detection of the plugin and its procedures."""

import pytest

from tests.conftest import SRC

# Directories of the home of an agent, as Claude Code 2.1.358 and Codex 0.180.0 lay them out.
CACHED = "plugins/cache/superpowers-dev/superpowers/7.1.0"
SYNCED = "plugins/synced/org/48211653"
SKILL = "skills/using-superpowers/SKILL.md"


def put(project, *paths):
    """Writes files into the home of agents.fake."""
    for path in paths:
        file = project.machine.home / ".fake" / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text("text\n", encoding="utf-8")


@pytest.mark.parametrize("files, found", [
    ([], False),
    ([f"{CACHED}/{SKILL}"], True),
    ([f"{SYNCED}/{SKILL}"], True),
    (["plugins/cache/market/other/1.0.0/skills/other/SKILL.md"], False),
    ([f"plugins/marketplaces/superpowers-dev/{SKILL}"], False),       # магазин подключен, плагин не поставлен
    ([f"{CACHED}/{SKILL}", f"{CACHED}/.orphaned_at"], False),         # удаленный плагин Claude Code убирает не сразу
])
@pytest.mark.parametrize("agent", ["fake", None])
def test_superpowers_is_present_when_the_agent_has_the_plugin(project, detect, agent, files, found):
    project.config({"methodology": "superpowers"})
    put(project, *files)
    answer = detect(agent)
    assert answer["present"] == found
    assert found or answer["reason"]


@pytest.fixture
def task(issue):
    """Project of issue-dev with the methodology connected."""
    issue.config({"tracker": {"path": str(issue.fake("tracker.fake"))}, "methodology": "superpowers"})
    issue.commit("superpowers")
    return issue


def test_run_takes_both_procedures_of_superpowers(task, planned):
    put(task, f"{CACHED}/{SKILL}")
    prompts = SRC / "modules/methodology/extensions/superpowers/prompts"
    plan, implement = planned("superpowers")
    assert (prompts / "plan.md").read_text(encoding="utf-8").strip() in plan
    assert (prompts / "implement.md").read_text(encoding="utf-8").strip() in implement


def test_run_is_refused_without_the_plugin(task):
    result = task.ah("workflow", "run", "issue-dev", "--issue", "7", "--plan", "superpowers")
    assert result.refused(2)
    assert "methodology.superpowers" in result.err


def test_doctor_names_what_superpowers_of_a_personal_layer_write_to_git(unignored):
    assert "docs/superpowers/" in unignored("superpowers")
    assert not unignored("superpowers", "docs/superpowers/")
