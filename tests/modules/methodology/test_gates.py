"""Gate methodology/requirements-registry: rows of the requirements registry follow the files of the diff."""

import pytest

GATE = "methodology/requirements-registry"
REGISTRY = "docs/platform/requirements/registry.md"


def register(project, *evidence):
    rows = [f"| **FR-{number:03}** | Payment | {files} |\n" for number, files in enumerate(evidence, 1)]
    project.write(REGISTRY, "| Id | Requirement | Evidence |\n| --- | --- | --- |\n" + "".join(rows))


@pytest.fixture
def task(project):
    """Branch of a task whose base has the gate on, two files of evidence and three requirements."""
    project.config({"methodology": [], "checks": {GATE: {}}})
    project.write("src/app/pay.py", "pay = 1\n")
    project.write("src/app/kept.py", "kept = 1\n")
    register(project, "`src/app/pay.py`", "`app/{pay,kept}.py`", "`src/app/kept.py`, `pay.py`")
    project.commit("payment")
    project.git("switch", "-qc", "feature/1-pay")
    return project


def rows(project):
    """Ids of requirements in the findings of the gate."""
    result = project.ah("gate", GATE)
    assert result.code == (1 if result.lines() else 0), result.err or result.out
    lines = (project.root / REGISTRY).read_text(encoding="utf-8").splitlines()
    return [lines[int(line.split(f"{REGISTRY}:")[1].split(":")[0]) - 1].split("**")[1] for line in result.lines()]


def test_row_with_a_deleted_file_is_a_finding(task):
    task.write("src/app/kept.py", "kept = 2\n")
    assert rows(task) == []
    (task.root / "src/app/pay.py").unlink()
    assert rows(task) == ["FR-001", "FR-002", "FR-003"]


def test_row_whose_name_finds_the_renamed_file_stays(task):
    (task.root / "src/billing").mkdir()
    task.git("mv", "src/app/pay.py", "src/billing/pay.py")
    task.commit("billing")
    assert rows(task) == ["FR-001", "FR-002"]


def test_changed_row_is_not_a_finding(task):
    (task.root / "src/app/pay.py").unlink()
    register(task, "removed with `src/app/pay.py`", "`app/{pay,kept}.py`", "`src/app/kept.py`")
    assert rows(task) == ["FR-002"]


def test_markdown_link_names_one_file_from_the_registry(task):
    for path in ("README.md", "docs/platform/README.md", "docs/platform/requirements/README.md"):
        task.write(path, "text\n")
    register(task, "[root](../../../README.md)", "[README.md](../README.md#pay)", "[near](<README.md>)", "[platform](../README.md), `README.md`")
    task.commit("readme")
    task.git("branch", "-f", "main")
    (task.root / "README.md").unlink()
    (task.root / "docs/platform/requirements/README.md").unlink()
    assert rows(task) == ["FR-001", "FR-003", "FR-004"]


def test_link_is_read_with_any_label(task):
    task.write("src/app/[[...slug]]/page.tsx", "page\n")
    task.write("docs/platform/requirements/pay.png", "image\n")
    register(task, "[app/[[...slug]]/page.tsx](../../../src/app/[[...slug]]/page.tsx)", "[![pay](pay.png)](registry.md)")
    task.commit("route")
    task.git("branch", "-f", "main")
    (task.root / "src/app/[[...slug]]/page.tsx").unlink()
    (task.root / "docs/platform/requirements/pay.png").unlink()
    assert rows(task) == ["FR-001", "FR-002"]


def test_word_of_the_text_is_not_a_file(task):
    task.write("bin/deploy", "run\n")
    register(task, "deploy after payment, or never deploy.", "`deploy`")
    task.commit("deploy")
    task.git("branch", "-f", "main")
    (task.root / "bin/deploy").unlink()
    assert rows(task) == ["FR-002"]


def test_every_file_of_a_list_in_braces_is_checked(task):
    for directory in ("web", "api"):
        task.write(f"src/{directory}/config.py", f"{directory} = 1\n")
    register(task, "`{web,api}/config.py`", "`api/config.py`")
    task.commit("configs")
    task.git("branch", "-f", "main")
    (task.root / "src/web/config.py").unlink()
    assert rows(task) == ["FR-001"]


def test_registry_that_moves_is_checked_in_its_new_place(task):
    task.config({"methodology": [], "checks": {GATE: {"registry": "docs/requirements.md"}}})
    task.git("mv", REGISTRY, "docs/requirements.md")
    (task.root / "src/app/pay.py").unlink()
    result = task.ah("gate", GATE)
    assert (result.code, len(result.lines())) == (1, 3), result.err or result.out


def test_registry_that_cannot_be_checked_is_not_a_success(task):
    (task.root / REGISTRY).unlink()
    assert (task.ah("gate", GATE).code, REGISTRY in task.ah("gate", GATE).out) == (1, True)
    for path in ("docs/typo.md", "docs/platform"):
        task.config({"methodology": [], "checks": {GATE: {"registry": path}}})
        assert (task.ah("gate", GATE).code, path in task.ah("gate", GATE).out) == (3, True)
