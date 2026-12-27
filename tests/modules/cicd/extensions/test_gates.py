"""Gates over files of CI."""

import pytest


def gate(ci, name, text, path=None):
    """Exit code of a gate over a file of CI and its output."""
    place = path or (".github/workflows/x.yml" if ci.server.name == "github" else ".gitlab/ci/x.yml")
    ci.write(place, text)
    result = ci.ah("gate", f"cicd.{ci.server.use}/{name}")
    assert result.code in (0, 1), result.err
    return result.code, result.out


# Раннер идет с -e: поиск без совпадения кончается кодом 1 и роняет задание.
@pytest.mark.parametrize("command, code", [
    ("found=$(grep x file)", 1),
    ("found=$(grep x file || true)", 0),
    ("grep -q x file", 0),
    ("found=$(cat file)", 0),
])
def test_search_in_a_substitution_has_to_allow_no_match(ci, command, code):
    found, out = gate(ci, "ci-shell", ci.server.script.format(command))
    assert found == code
    if code:
        assert "x.yml:" in out


def test_function_that_ends_with_a_search_is_named(ci):
    indent = "          " if ci.server.name == "github" else "      "
    text = f"\n{indent}".join(["pick() {", "  grep x file", "}", "found=$(pick)"])
    assert gate(ci, "ci-shell", ci.server.script.format(text))[0] == 1


# Своя оболочка одного шага соседнего не касается.
def test_shell_without_errexit_covers_only_its_step(github):
    first = "jobs:\n  one:\n    steps:\n      - run: found=$(grep a b)\n        shell: bash {0}\n"
    assert gate(github, "ci-shell", first)[0] == 0
    assert gate(github, "ci-shell", first + "      - run: found=$(grep a b)\n")[0] == 1


# Пустая строка и оболочка другого шага блок defaults не продолжают.
def test_default_shell_is_that_of_its_block(github):
    steps = "    steps:\n" + "      - run: make x\n" * 20 + "      - run: found=$(grep a b)\n"
    other = "      - run: make\n        shell: bash {0}\n"
    assert gate(github, "ci-shell", "defaults:\n  run:\n    shell: bash\n\njobs:\n  one:\n" + steps + other)[0] == 1
    assert gate(github, "ci-shell", "defaults:\n  run:\n    shell: bash {0}\n\njobs:\n  one:\n" + steps)[0] == 0
    assert gate(github, "ci-shell", "jobs:\n  one:\n    defaults:\n      run:\n        shell: bash {0}\n" + steps)[0] == 0


@pytest.mark.parametrize("value, code", [
    ("github.event.pull_request.title", 1), ("github.head_ref", 1), ("github.event.comment.body", 1),
    ("github.sha", 0), ("github.event.pull_request.number", 0),
])
def test_text_of_a_stranger_may_not_get_into_a_script(github, value, code):
    text = f"jobs:\n  one:\n    steps:\n      - run: echo '${{{{ {value} }}}}'\n        env:\n          SAFE: ${{{{ github.head_ref }}}}\n"
    assert gate(github, "ci-shell", text)[0] == code


def test_one_name_has_one_spelling_in_all_files(ci):
    named = "jobs:\n  one:\n    steps:\n      - name: {}\n        run: make\n" if ci.server.name == "github" else "{}:\n  script: [make]\n"
    assert gate(ci, "ci-names", named.format("Run tests"))[0] == 0
    other = ".github/workflows/y.yml" if ci.server.name == "github" else ".gitlab-ci.yml"
    code, out = gate(ci, "ci-names", named.format("run-tests"), other)
    assert code == 1 and "Run tests" in out and "run-tests" in out


def test_job_may_be_named_as_a_stage(gitlab):
    assert gate(gitlab, "ci-names", "Build:\n  stage: build\n  script: [make]\n")[0] == 0


@pytest.mark.parametrize("uses, code", [
    ("actions/checkout@v4", 1), ("team/act@main", 1), (f"actions/checkout@{'a' * 40} # v4", 0), ("./.github/actions/own", 0),
    (f"docker://alpine@sha256:{'a' * 64}", 0), ("docker://alpine:3", 1),
])
def test_actions_are_pinned_to_a_commit(github, uses, code):
    short = uses.partition(" ")[0]
    assert gate(github, "action-pins", f"jobs:\n  one:\n    steps:\n      - {{name: Take, uses: {short}}}\n")[0] == code
    assert gate(github, "action-pins", f"jobs:\n  one:\n    steps:\n      - uses: {uses}\n")[0] == code
