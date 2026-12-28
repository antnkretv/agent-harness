"""Gate security.gitleaks/secrets and its doctor check."""

import hashlib
import json
import sys
import tarfile
import textwrap

import pytest

from tests.conftest import VERSION

GATE = "security.gitleaks/secrets"
SECRET = "-".join(["made", "up", "value"])
# Ведет себя как gitleaks: находит SECRET, скрывает его только с --redact, .gitignore не знает, .git проверяет, как
# настоящий без правил по умолчанию, конфиг берет из --config, исключение с targetRules через extend не видит.
GITLEAKS = f"#!{sys.executable}\nSECRET = {SECRET!r}\n" + textwrap.dedent('''\
    import argparse, json, os, re, subprocess, sys, tomllib
    from pathlib import Path

    parser = argparse.ArgumentParser()
    parser.add_argument("kind", choices=["git", "dir"])
    parser.add_argument("place")
    for name in ("--config", "--log-opts", "--report-format", "--report-path", "--log-level"):
        parser.add_argument(name)
    parser.add_argument("--redact", nargs="?", const="100")
    parser.add_argument("--exit-code", type=int, default=1)
    args = parser.parse_known_args()[0]
    skipped, file = [], args.config or (".gitleaks.toml" if Path(".gitleaks.toml").exists() else None)
    direct = file
    while file:
        if not Path(file).exists():
            sys.exit(f"FTL no config {file}")
        config = tomllib.loads(Path(file).read_text(encoding="utf-8"))
        skipped += [mask for allowed in config.get("allowlists", []) for mask in allowed["paths"]
                    if file == direct or "targetRules" not in allowed]
        file = config.get("extend", {}).get("path")
    found = []
    if args.kind == "git":
        log = subprocess.run(["git", "log", "-p", "-U0", *args.log_opts.split()], capture_output=True, text=True)
        path = ""
        for line in log.stdout.splitlines():
            path = line[6:] if line.startswith("+++ b/") else path
            if line.startswith("+") and SECRET in line:
                found.append((path, "in history"))
    else:
        files = [path.relative_to(args.place) for path in Path(args.place).rglob("*") if path.is_file()]
        found = [(path.as_posix(), "in the tree") for path in files
                 if SECRET in path.read_text(encoding="utf-8", errors="replace")]
    found = [(path, place) for path, place in found if not any(re.search(mask, path) for mask in skipped)]
    shown = "REDACTED" if args.redact else SECRET
    if found and args.log_level != "error":
        print("WRN", shown)
    results = [{"ruleId": "token", "message": {"text": f"{shown} {place}"},
                "locations": [{"physicalLocation": {"artifactLocation": {"uri": path}, "region": {"startLine": 1}}}]}
               for path, place in found]
    Path(args.report_path).write_text(json.dumps({"version": "2.1.0", "runs": [{"results": results}]}), encoding="utf-8")
    sys.exit(args.exit_code if found else 0)
    ''')


def put(project, code=GITLEAKS):
    project.machine.env()
    program = project.machine.home / "bin" / "gitleaks"
    program.write_text(code, encoding="utf-8")
    program.chmod(0o755)


def scan(project, *args, **settings):
    """Runs the gate, returns the exit code and the found files with the place of the secret."""
    project.config({"security": {"use": "gitleaks", **settings}, "checks": {GATE: {}}})
    result = project.ah("gate", GATE)
    assert SECRET not in result.out + result.err
    return result.code, sorted((line.split()[1].rstrip(":").partition(":")[0], line.partition("REDACTED ")[2])
                               for line in result.lines()) if result.code == 1 else result.out


@pytest.fixture
def branch(project):
    """Branch from a base that has a secret of its own in the history."""
    put(project)
    project.write("old.txt", SECRET)
    project.commit("old")
    project.git("rm", "-q", "old.txt")
    project.commit("clean")
    project.git("checkout", "-q", "-b", "task")
    return project


def test_branch_without_secrets_passes(branch):
    branch.write("new.txt", "text\n")
    branch.commit("new")
    assert scan(branch) == (0, "")


def test_secret_is_found_in_the_history_of_the_branch_and_in_the_working_tree(branch):
    branch.write("gone.txt", SECRET)
    branch.commit("gone")
    branch.git("rm", "-q", "gone.txt")
    branch.commit("clean")
    branch.write("sub/new.txt", SECRET)
    assert scan(branch) == (1, [("gone.txt", "in history"), ("sub/new.txt", "in the tree")])


# 1.x: gitleaks dir не учитывает .gitignore.
def test_ignored_files_are_skipped_only_in_the_working_tree(branch):
    branch.write(".gitignore", ".fake/\n.fake-ext/\nlocal/\n.env*\n")
    for path in ("local/deep/a.txt", ".env (1)", "local.txt"):
        branch.write(path, SECRET)
    branch.write("local/kept.txt", SECRET)
    branch.git("add", "-f", "local/kept.txt")
    branch.git("commit", "-q", "-m", "kept")
    assert scan(branch) == (1, [("local.txt", "in the tree"), ("local/kept.txt", "in history"),
                                ("local/kept.txt", "in the tree")])


# Текст коммита git хранит в .git/logs.
@pytest.mark.parametrize("file, settings", [(".gitleaks.toml", {}), ("lint/leaks.toml", {"config": "lint/leaks.toml"})])
def test_config_of_the_project_works_in_both_scans(branch, file, settings):
    branch.write(file, "[[allowlists]]\ntargetRules = ['token']\npaths = ['^samples/']\n")
    branch.write("samples/a.txt", SECRET)
    branch.commit(f"samples {SECRET}")
    assert scan(branch, **settings) == (0, "")


@pytest.mark.parametrize("code", [
    None,
    "#!/bin/sh\necho broken; exit 1\n",
    # Так gitleaks 8.30.1 выходит, когда git внутри него отказал.
    GITLEAKS.replace("sys.exit(args.exit_code if found else 0)", "print('ERR broken')"),
], ids=["absent", "failed", "error in the log"])
def test_program_that_did_not_scan_is_an_error_with_its_cause(branch, code):
    if code:
        put(branch, code)
    else:
        (branch.machine.home / "bin" / "gitleaks").unlink()
    result, output = scan(branch)
    assert result == 3
    assert ("broken" if code else "ah install") in output.partition(GATE)[2] and "secrets.py" not in output


# Выпуск с программой из подставного источника приходит с зеркала: ah install сверяет сумму его архива.
@pytest.fixture
def released(project, tmp_path):
    """Project whose release installs the program without the network."""
    put(project)
    [release] = project.machine.cache.glob("kit/*")
    file = release / "modules" / "security" / "extensions" / "gitleaks" / "extension.json"
    manifest = json.loads(file.read_text(encoding="utf-8"))
    pin = manifest["tools"]["gitleaks"]
    pin.pop("archives", None)
    pin["install"] = f"cp {project.machine.home / 'bin' / 'gitleaks'} gitleaks"
    file.write_text(json.dumps(manifest), encoding="utf-8")
    archive = tmp_path / "mirror" / "download" / f"v{VERSION}" / f"agent-harness-{VERSION}.tar.gz"
    archive.parent.mkdir(parents=True)
    with tarfile.open(archive, "w:gz") as tar:
        tar.add(release, release.name)
    project.lock(sha256=hashlib.sha256(archive.read_bytes()).hexdigest())
    project.machine.write_config({"mirror": (tmp_path / "mirror").as_uri()})
    return project


def test_doctor_names_the_program_that_is_not_installed(released):
    def named():
        return [line for line in released.ah("doctor").lines() if line.startswith("security.gitleaks/")]

    released.config({"security": "gitleaks", "checks": {GATE: "off"}})
    assert not named()
    released.config({"security": "gitleaks", "checks": {GATE: {}}})
    [line] = named()
    assert "ah install" in line
    assert released.ah("install").code == 0
    assert not named()
