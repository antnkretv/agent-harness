"""Extension methodology.speckit: detection and setup of Spec Kit, its procedures and the gate spec-tracks."""

import json
import sys
import textwrap

import pytest

from tests.conftest import AGENTS_FAKE, SRC, write_extension

GATE = "methodology.speckit/spec-tracks"
STATE = ".specify/integration.json"
ANSWERS = {"mode": "project", "agents": "fake", "tracker": "none", "language": "en", "preset": "minimal",
           "methodology": "speckit", "release.versionFile": "VERSION"}

# Keeps the state the way Spec Kit 1.5.1 does and knows only agents.fake.
SPECIFY = textwrap.dedent(f"""\
    #!{sys.executable}
    import json, sys
    from pathlib import Path

    args, state = sys.argv[1:], Path("{STATE}")
    with Path(".fake/specify").open("a") as log:
        log.write(" ".join(args) + "\\n")
    agent = args[args.index("--integration") + 1] if args[0] == "init" else args[2]
    if agent != "fake":
        sys.exit(f"Error: Unknown integration '{{agent}}'")
    if args[0] == "init" and not {{"--here", "--force", "--non-interactive", "--ignore-agent-tools"}} <= set(args):
        sys.exit("Error: a question to the human")
    installed = json.loads(state.read_text())["installed_integrations"] if state.exists() else []
    state.parent.mkdir(exist_ok=True)
    state.write_text(json.dumps({{"installed_integrations": [*installed, agent]}}))
""")


def specify(project):
    """Puts the stub of Spec Kit into PATH."""
    project.write(".fake/specify", "")
    project.machine.env()
    program = project.machine.home / "bin" / "specify"
    program.write_text(SPECIFY, encoding="utf-8")
    program.chmod(0o755)


def calls(project):
    return (project.root / ".fake/specify").read_text(encoding="utf-8").splitlines()


def installed(project, *agents):
    project.write(STATE, json.dumps({"installed_integrations": agents}))


def second_agent(project):
    write_extension(project.fake("agents.other"), {**AGENTS_FAKE, "id": "agents.other"})


@pytest.mark.parametrize("agent, present, found", [
    ("fake", [], False),
    ("fake", ["fake"], True),
    ("fake", ["other"], False),
    ("agents.other", ["other"], True),
    (None, ["other"], True),
    ("claude-code", ["claude"], True),
    ("cursor", ["cursor-agent"], True),
])
def test_spec_kit_is_present_when_it_is_installed_for_the_agent_of_the_step(project, detect, agent, present, found):
    second_agent(project)
    config = project.base_config() | {"methodology": "speckit"}
    config["agents"] = [config["agents"], {"path": str(project.fake("agents.other"))}, "claude-code", "cursor"]
    project.write(".ah/config.yaml", json.dumps(config))
    if present:
        installed(project, *present)
    answer = detect(agent)
    assert answer["present"] == found
    assert found or answer["reason"]


def test_agent_of_an_older_state_is_known(project, detect):
    project.config({"methodology": "speckit"})
    project.write(STATE, json.dumps({"integration": "fake"}))
    assert detect("fake")["present"]


@pytest.fixture
def fresh(bare):
    """Repository before ah init that sees the fake agents and hosting by name."""
    second_agent(bare)
    bare.manifest("git.fake", detect={"remote": "git.example.com"})
    for name in ("agents.fake", "agents.other", "git.fake"):
        target = bare.root / ".ah" / "extensions" / name
        target.parent.mkdir(parents=True, exist_ok=True)
        bare.fake(name).rename(target)
    bare.git("remote", "add", "origin", "https://git.example.com/x.git")
    return bare


def init(project, **answers):
    return project.ah("init", *(arg for key, value in {**ANSWERS, **answers}.items() for arg in ("--answer", f"{key}={value}")))


def test_init_has_spec_kit_set_up_the_project_for_the_agent(fresh):
    specify(fresh)
    result = init(fresh)
    assert result.code in (0, 1), result.err
    assert json.loads((fresh.root / STATE).read_text(encoding="utf-8"))["installed_integrations"] == ["fake"]
    assert len(calls(fresh)) == 1


def test_init_adds_the_agent_to_a_project_that_has_spec_kit(fresh):
    specify(fresh)
    installed(fresh, "other")
    result = init(fresh)
    assert result.code in (0, 1), result.err
    assert calls(fresh) == ["integration install fake"]


def test_init_keeps_templates_of_a_project_without_the_state(fresh):
    specify(fresh)
    fresh.write(".specify/templates/spec-template.md", "# Ours\n")
    result = init(fresh)
    assert result.code in (0, 1), result.err
    assert calls(fresh) == ["integration install fake"]


@pytest.mark.parametrize("committed, ignored, named", [
    ([STATE, ".fake-agent"], "", True),
    ([], ".specify/\n.fake-agent/\n", True),
    ([".specify"], "", True),
    ([".specify", ".fake-agent"], ".specify/feature.json\nnode_modules/\n", False),
])
def test_init_leaves_spec_kit_of_the_agent_alone_and_names_files_out_of_git(fresh, committed, ignored, named):
    specify(fresh)
    installed(fresh, "fake")
    fresh.write(".fake-agent/skills/speckit-plan/SKILL.md", "Plan\n")
    fresh.write(".specify/init-options.json", "{}\n")
    fresh.write(".git/info/exclude", ignored)
    if committed:
        fresh.git("add", *committed)
        fresh.git("commit", "-qm", "spec kit")
    fresh.write(".specify/feature.json", "{}\n")
    fresh.write("node_modules/kit/skills/speckit-plan/SKILL.md", "Plan\n")
    result = init(fresh)
    assert result.code in (0, 1), result.err
    assert calls(fresh) == []
    assert (".specify/" in result.out) == named


def test_init_without_the_program_is_refused(fresh):
    result = init(fresh)
    assert result.refused(3)
    assert "specify" in result.err
    assert not (fresh.root / ".ah/config.yaml").exists()


def test_init_refuses_with_the_reason_of_spec_kit(fresh):
    specify(fresh)
    result = init(fresh, agents="other")
    assert result.refused(3)
    assert "Unknown integration 'other'" in result.err


@pytest.fixture
def tracks(project):
    """Branch whose base has the gate on and two tracks."""
    project.config({"methodology": "speckit", "checks": {GATE: {}}})
    for track in ("001-notes", "20261130-180905-search"):
        project.write(f"specs/{track}/spec.md", "# Spec\n")
    project.commit("tracks")
    project.git("switch", "-qc", "feature/1-notes")
    return project


def found(project):
    """Places of the findings of the gate."""
    result = project.ah("gate", GATE)
    assert result.code == (1 if result.lines() else 0), result.err or result.out
    return result.lines()


@pytest.mark.parametrize("track", ["001-notes", "20261130-180905-search"])
def test_path_of_a_removed_track_is_a_finding(tracks, track):
    tracks.write("docs/notes.md", f"# Notes\n\nSee `specs/{track}/spec.md` and [spec](../specs/{track}/).\n")
    tracks.write("src/notes.py", f"# specs/{track}\n")
    assert found(tracks) == []
    tracks.git("rm", "-rq", f"specs/{track}")
    lines = found(tracks)
    assert len(lines) == 2
    assert "docs/notes.md:3" in lines[0] and "src/notes.py:1" in lines[1]
    assert all(track in line for line in lines)


def test_change_of_a_document_alone_is_checked(tracks):
    tracks.write("docs/notes.md", "See specs/002-gone/spec.md\n")
    result = tracks.ah("gate")
    assert result.code == 1
    assert "docs/notes.md:1" in result.out


def test_example_in_a_skill_and_a_path_of_another_directory_are_not_findings(tracks):
    tracks.write(".claude/skills/speckit-specify/SKILL.md", "For example, `specs/003-user-auth`.\n")
    tracks.write("docs/notes.md", "See vendor/specs/003-user-auth and specs/README.md.\n")
    tracks.write("logo.bin", "").write_bytes(b"\xff\xfe specs/003-user-auth")
    tracks.write("specs/001-notes/plan.md", "# Plan\n")
    assert found(tracks) == []


def test_run_takes_both_procedures_of_spec_kit(issue, planned):
    issue.config({"tracker": {"path": str(issue.fake("tracker.fake"))}, "methodology": "speckit"})
    installed(issue, "fake")
    issue.commit("spec kit")
    prompts = SRC / "modules/methodology/extensions/speckit/prompts"
    plan, implement = planned("speckit")
    assert (prompts / "plan.md").read_text(encoding="utf-8").strip() in plan
    assert (prompts / "implement.md").read_text(encoding="utf-8").strip() in implement


def test_run_is_refused_when_spec_kit_is_not_set_up(issue):
    issue.config({"tracker": {"path": str(issue.fake("tracker.fake"))}, "methodology": "speckit"})
    result = issue.ah("workflow", "run", "issue-dev", "--issue", "7", "--plan", "speckit")
    assert result.refused(2)
    assert "methodology.speckit" in result.err
