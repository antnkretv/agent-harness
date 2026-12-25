"""git.parse-ref and git.render-ref: names by the templates of the settings."""

import pytest

NAMES = [
    ("commit-title", {"Type": "feat", "Scope": "api", "Breaking": "!", "IssueKey": "PROJ-7", "Summary": "Add notes"},
     "feat(api)!: PROJ-7 Add notes", {"type": "feat", "scope": "api", "breaking": True, "key": "PROJ-7", "summary": "Add notes"}),
    ("commit-title", {"Type": "fix", "Scope": "", "Summary": "Keep notes"}, "fix: Keep notes", {"type": "fix", "summary": "Keep notes"}),
    ("branch-name", {"Flow": "feature", "IssueKeyLower": "proj-7", "Slug": "add-notes"}, "feature/proj-7-add-notes",
     {"flow": "feature", "key": "PROJ-7", "summary": "add-notes"}),
    ("branch-name", {"Flow": "chore", "Slug": "add-notes"}, "chore/add-notes", {"flow": "chore", "summary": "add-notes"}),
    ("release-branch", {"Version": "1.2.0"}, "release/1.2.0", {"version": "1.2.0"}),
    ("hotfix-branch", {"Version": "1.2.1"}, "hotfix/1.2.1", {"version": "1.2.1"}),
    ("back-merge-branch", {"Tag": "v1.2.0"}, "back-merge/v1.2.0", {"tag": "v1.2.0"}),
]


def parse(repo, template, text):
    found = repo.done("parse-ref", kind="commit-title" if template == "commit-title" else "branch", text=text)
    return {name: value for name, value in found.items() if value}


@pytest.mark.parametrize("template, given, name, fields", NAMES)
def test_name_is_rendered_and_parsed_back(repo, template, given, name, fields):
    assert repo.done("render-ref", kind=template, vars=given) == {"name": name}
    assert parse(repo, template, name) == {"valid": True, "template": template, **fields}


def test_templates_and_lists_come_from_the_settings(repo):
    repo.config({"git": {"commit-title": "[${IssueKey}] ${Type}: ${Summary}", "commit-types": ["add"],
                         "branch-name": "${Flow}-${Slug}", "branch-flows": ["task"]}})
    assert repo.done("render-ref", kind="commit-title", vars={"Type": "add", "Summary": "Notes"}) == {"name": "add: Notes"}
    assert parse(repo, "commit-title", "[PROJ-7] add: Notes")["key"] == "PROJ-7"
    assert parse(repo, "branch-name", "task-notes")["flow"] == "task"
    assert parse(repo, "commit-title", "feat: Notes")["errors"]


@pytest.mark.parametrize("template, text", [
    ("commit-title", "Add notes"), ("commit-title", "feature: Add notes"), ("branch-name", "notes"), ("branch-name", "task/notes"),
])
def test_name_outside_the_template_or_the_lists_has_errors(repo, template, text):
    found = repo.done("parse-ref", kind="commit-title" if template == "commit-title" else "branch", text=text)
    assert found["valid"] is False and found["errors"]
