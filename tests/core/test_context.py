"""core.api.context and ah show."""

import pytest

from core.api import context
from core.api.types import TemplateMissing

NOTE = {"Title": "T", "Body": "B", "Key": "#1"}


def test_diff_includes_committed_uncommitted_and_untracked(in_project):
    in_project.git("checkout", "-q", "-b", "task")
    in_project.write("committed.txt", "1")
    in_project.commit("one")
    in_project.write("README.md", "changed\n")
    in_project.write("untracked.txt", "new")
    assert sorted(context.diff("main")) == ["README.md", "committed.txt", "untracked.txt"]


def test_diff_defaults_to_configured_base(in_project):
    in_project.git("checkout", "-q", "-b", "next")
    in_project.write("next.txt", "1")
    in_project.config({"base": "next"})
    in_project.commit("next")
    in_project.git("checkout", "-q", "-b", "task")
    in_project.write("x.txt", "1")
    in_project.commit("task")
    assert context.diff() == ["x.txt"]


def test_render_substitutes_values(in_project):
    in_project.write(".ah/templates/t-owner/hello.md", "Hello, ${Name}!\n")
    assert context.render("t-owner/hello", {"Name": "Ann"}).strip() == "Hello, Ann!"


def test_render_shows_a_list_by_items_and_the_rest_as_json(in_project):
    in_project.write(".ah/templates/t-owner/report.md", "${text}\n${none}\n${found}\n${fix} ${count}\n")
    found = [{"query": "up == 0", "result": "one\ntwo"}, {"kind": "read", "lines": [1, 2]}, "plain"]
    assert context.render("t-owner/report", {"text": "Down", "none": None, "found": found, "fix": True, "count": 3, "extra": []}) == (
        "Down\n\n- query: up == 0; result: one\n  two\n- kind: read; lines: [1, 2]\n- plain\ntrue 3\n")


def test_render_kit_template(in_project):
    assert context.render("hub/note", NOTE).splitlines()[0] == "T"


def test_render_project_template_overrides_kit_template(in_project):
    in_project.write(".ah/templates/hub/note.md", "Project ${Body}\n")
    assert context.render("hub/note", {"Body": "text"}).strip() == "Project text"


def test_render_append_file_extends_kit_template(in_project):
    in_project.write(".ah/templates/hub/note.append.md", "Tail ${Key}\n")
    rendered = context.render("hub/note", NOTE)
    assert rendered.startswith("T\n\nB\n\nTask: #1\n")
    assert rendered.rstrip().endswith("Tail #1")


def test_render_unknown_template_raises(in_project):
    with pytest.raises(TemplateMissing):
        context.render("t-owner/none", {})


def test_show_prompt_and_template_of_core(project):
    assert project.ah("show", "prompt", "no-owner/no-prompt").refused(2)
    result = project.ah("show", "template", "hub/note")
    assert result.code == 0 and result.out.strip()


def test_show_unknown_kind_is_invalid(project):
    assert project.ah("show", "nothing").refused(2)
