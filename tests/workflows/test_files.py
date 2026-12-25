"""Files of the built-in workflows: ah doctor accepts them, and every name of data has a source and a reader."""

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
