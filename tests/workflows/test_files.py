"""Files of the built-in workflows: ah doctor accepts them, data have a source and a reader, and declared files exist."""

import json

import pytest

from tests.conftest import SRC


@pytest.mark.parametrize("name", ["diagnose", "issue_dev", "release", "reply"])
def test_data_have_a_source_and_a_reader(project, name):
    from core.lib import yaml

    directory = SRC / "workflows" / name
    workflow = yaml.load((directory / "workflow.yaml").read_text(encoding="utf-8"))
    stages = [yaml.load(path.read_text(encoding="utf-8")) for path in directory.glob("stages/*/stage.yaml")]
    texts = [json.dumps(owner) for owner in (workflow, *stages)]
    # Данные с kind: failure пишет сам движок.
    unwritten = [key for key, spec in workflow.get("data", {}).items() if "input" not in spec and spec.get("kind") != "failure"
                 and not any(stage.get("writes", {}).get(key) for stage in stages)]
    unread = [key for key in workflow.get("data", {})
              if not any(key in stage.get("reads", {}) for stage in stages) and not any(f".data.{key}" in text for text in texts)]
    assert not unwritten and not unread
    assert not [line for line in project.ah("doctor").lines() if f"/workflows/{name}/" in line]


# Запуск называет только гейт без кода, а о правиле хука и о тексте без файла молчит.
@pytest.mark.parametrize("name", ["diagnose", "issue_dev", "release", "reply"])
def test_declared_gates_hook_rules_and_texts_have_files(name):
    from core.lib import yaml

    directory = SRC / "workflows" / name
    lost = []
    for file in (directory / "workflow.yaml", *directory.glob("stages/*/stage.yaml")):
        declared, own = yaml.load(file.read_text(encoding="utf-8")), file.parent
        wanted = [[own / gate["run"]] for gate in declared.get("gates", {}).values()]
        wanted += [[own / "hooks" / f"{rule.replace('-', '_')}.py"] for rule in declared.get("hooks", {})]
        for step in declared.get("steps", []):
            given = step.get("with", {})
            wanted += [[place / "prompts" / f"{reviewer}.md" for place in (own, directory)] for reviewer in given.get("reviewers", [])]
            wanted += [[own / "contracts" / f"{text.partition('/')[2]}.md"] for text in (step.get("report"), given.get("prompt")) if text]
            if "template" in given:
                wanted.append([place / "templates" / f"{given['template'].partition('/')[2]}.md" for place in (own, directory)])
        lost += [f"{file.parent.name}: {files[0].name}" for files in wanted
                 if not any(path.is_file() and path.read_text(encoding="utf-8").strip() for path in files)]
    assert not lost
