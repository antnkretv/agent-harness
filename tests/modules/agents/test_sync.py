"""ah sync of the agents module: files ah-*, their links and entries in the hooks of the user."""

import json
import shutil

import pytest

SUBAGENTS = {f"agents/ah-{name}.md" for name in ("developer", "reviewer", "tester")}
KIT = SUBAGENTS | {f"skills/ah-{name}/SKILL.md" for name in ("dev", "diagnose", "registry", "release", "reply")}


def laid(project, root=".fake-agent"):
    """Files under a directory of an agent."""
    place = project.root / root
    return {path.relative_to(place).as_posix() for path in place.rglob("*") if path.is_file()}


def sync(project, *args, code=0):
    result = project.ah("sync", *args)
    assert result.code == code, result.err or result.out
    return result


def hooks(project):
    return json.loads(project.user_file.read_text(encoding="utf-8"))


def test_agent_gets_skills_and_subagents_outside_git(agents):
    agents.workflow("t-own", {"main": []})
    agents.write(".fake-agent/skills/own/SKILL.md", "own\n")
    agents.commit("own skill")
    sync(agents)
    assert laid(agents) == KIT | {"skills/ah-t-own/SKILL.md", "skills/own/SKILL.md"}
    skill = (agents.root / ".fake-agent/skills/ah-dev/SKILL.md").read_text(encoding="utf-8")
    assert skill.startswith("---\nname: ah-dev\n") and "ah workflow run issue-dev" in skill
    assert not agents.git("status", "--porcelain")


def test_several_agents_share_one_copy(agents):
    agents.with_agent("shared", capabilities={"dirs": {
        "native": ".agents/", "skills": ".agents/skills/", "readsAgentsDir": True}})
    agents.commit("two agents")
    sync(agents)
    assert laid(agents, ".agents") == laid(agents) == KIT
    for name in KIT:
        assert (agents.root / ".fake-agent" / name).resolve() == agents.root / ".agents" / name
        assert not (agents.root / ".agents" / name).is_symlink()
    assert not agents.git("status", "--porcelain")
    agents.config()
    assert "restart" not in sync(agents).out
    assert laid(agents) == KIT and not (agents.root / ".agents").exists()
    assert not (agents.root / ".fake-agent/skills/ah-dev/SKILL.md").is_symlink()


# Так комплект 1.x отдает скиллы второму агенту.
def test_directory_of_an_agent_that_links_to_the_shared_one_gets_no_links(agents):
    agents.with_agent("other", capabilities={"dirs": {"native": ".other/", "skills": ".other/skills/"}})
    agents.write(".agents/skills/own/SKILL.md", "own\n")
    (agents.root / ".fake-agent").mkdir()
    (agents.root / ".fake-agent/skills").symlink_to("../.agents/skills")
    agents.commit("two agents")
    sync(agents)
    assert "ah workflow run issue-dev" in (agents.root / ".fake-agent/skills/ah-dev/SKILL.md").read_text(encoding="utf-8")
    assert not (agents.root / ".agents/skills/ah-dev/SKILL.md").is_symlink()
    assert not agents.git("status", "--porcelain")


def test_file_of_a_workflow_that_is_gone_is_removed(agents):
    agents.workflow("t-own", {"main": []})
    sync(agents)
    shutil.rmtree(agents.root / ".ah/workflows/t-own")
    sync(agents)
    assert laid(agents) == KIT


# Состояние машины пропало - так же, как у sync, который оборвали до записи списка.
@pytest.mark.parametrize("interrupted", [False, True])
def test_remove_takes_away_everything_sync_has_put(agents, interrupted):
    own = {"theme": "dark", "hooks": {"stop": [{"command": "mine"}]}}
    agents.user_file.parent.mkdir()
    agents.user_file.write_text(json.dumps(own), encoding="utf-8")
    exclude = agents.root / ".git/info/exclude"
    before = exclude.read_text(encoding="utf-8")
    sync(agents)
    if interrupted:
        shutil.rmtree(agents.machine.home / ".local/state/agent-harness")
        sync(agents)
    sync(agents, "--remove")
    assert not (agents.root / ".fake-agent").exists()
    assert exclude.read_text(encoding="utf-8") == before
    assert {**hooks(agents), "version": 1} == {**own, "version": 1}


def test_remove_leaves_no_hooks_file_sync_has_created(agents):
    sync(agents)
    sync(agents, "--remove")
    assert not agents.user_file.exists()


def test_hook_entries_join_the_ones_of_the_user_once(agents):
    agents.user_file.parent.mkdir()
    agents.user_file.write_text(json.dumps({"hooks": {"stop": [{"command": "mine"}]}}), encoding="utf-8")
    ours = {"command": "ah agents hook fake stop"}
    for told in (True, False):
        assert ("restart" in sync(agents).out) == told
        assert hooks(agents)["version"] == 1
        assert hooks(agents)["hooks"]["stop"] == [{"command": "mine"}, ours]
    agents.manifest("agents.fake", capabilities={"hooks": {"entry": {"timeout": 5}}})
    sync(agents)
    assert hooks(agents)["hooks"]["stop"] == [{"command": "mine"}, {**ours, "timeout": 5}]


def test_agent_without_the_form_of_an_entry_is_named(agents):
    agents.manifest("agents.fake", capabilities={"hooks": {"entry": None}})
    assert "agents.fake" in sync(agents, code=1).out
    assert laid(agents) == KIT and not agents.user_file.exists()


def test_unreadable_hooks_of_the_user_stay_as_they_are(agents):
    agents.user_file.parent.mkdir()
    agents.user_file.write_text("{ // mine\n}", encoding="utf-8")
    assert "~/.fake/hooks.json" in sync(agents, code=1).out
    assert agents.user_file.read_text(encoding="utf-8") == "{ // mine\n}"
    assert laid(agents) == KIT


def test_projects_of_one_machine_keep_the_hooks_of_each_other(agents):
    other = type(agents)(agents.root.parent / "other", agents.machine)
    shutil.copytree(agents.root, other.root)
    other.config()
    ours = {"command": "ah agents hook fake stop"}
    sync(agents)
    sync(other)
    other.manifest("agents.fake", capabilities={"hooks": {"entry": {"timeout": 5}}})
    sync(other)
    assert hooks(agents)["hooks"]["stop"] == [ours, {**ours, "timeout": 5}]
    sync(other, "--remove")
    assert hooks(agents)["hooks"]["stop"] == [ours]
    sync(agents, "--remove")
    assert not agents.user_file.exists()
