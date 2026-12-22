"""core.api.context and ah show."""

from pathlib import Path

import pytest

from core.api import context
from core.api.types import TemplateMissing

SRC = Path(__file__).resolve().parents[2] / "src"
COMMIT = {"Title": "T", "Body": "B", "Branch": "task", "IssueKey": "#1"}


def test_diff_includes_committed_uncommitted_and_untracked(in_project):
    in_project.git("checkout", "-q", "-b", "task")
    in_project.write("committed.txt", "1")
    in_project.commit("one")
    in_project.write("README.md", "changed\n")
    in_project.write("untracked.txt", "new")
    assert sorted(context.diff("main")) == ["README.md", "committed.txt", "untracked.txt"]


def test_diff_defaults_to_configured_base(in_project):
    in_project.git("checkout", "-q", "-b", "task")
    in_project.write("x.txt", "1")
    assert context.diff() == ["x.txt"]


def test_render_substitutes_values(in_project):
    in_project.write(".ah/templates/t-owner/hello.md", "Hello, ${Name}!\n")
    assert context.render("t-owner/hello", {"Name": "Ann"}).strip() == "Hello, Ann!"


def test_render_kit_template(in_project):
    assert context.render("git/commit-message", COMMIT).splitlines()[0] == "T"


def test_render_project_template_overrides_kit_template(in_project):
    in_project.write(".ah/templates/git/commit-message.md", "Project ${Body}\n")
    assert context.render("git/commit-message", {"Body": "text"}).strip() == "Project text"


def test_render_append_file_extends_kit_template(in_project):
    in_project.write(".ah/templates/git/commit-message.append.md", "Tail ${IssueKey}\n")
    kit = (SRC / "modules" / "git" / "templates" / "commit-message.md").read_text(encoding="utf-8")
    expected = kit
    for name, value in COMMIT.items():
        expected = expected.replace("${" + name + "}", value)
    rendered = context.render("git/commit-message", COMMIT)
    assert rendered.startswith(expected.rstrip())
    assert rendered.rstrip().endswith("Tail #1")


def test_render_unknown_template_raises(in_project):
    with pytest.raises(TemplateMissing):
        context.render("t-owner/none", {})


def test_show_prompt_and_template_of_core(project):
    assert project.ah("show", "prompt", "no-owner/no-prompt").refused(2)
    result = project.ah("show", "template", "git/commit-message")
    assert result.code == 0 and result.out.strip()


def test_show_unknown_kind_is_invalid(project):
    assert project.ah("show", "nothing").refused(2)
