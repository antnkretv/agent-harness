"""Code of the project: what runs of its files leave next to them."""

import json
import sys

GATE = """\
def gate(input):
    from .words import WORD
    return {"gate": input["gate"], "status": "failure", "findings": [{"ruleId": input["gate"], "message": {"text": WORD}}]}
"""
ACTION = f"""\
#!{sys.executable}
import json
from words import WORD

print(json.dumps({{"status": "success", "data": {{"url": WORD}}}}))
"""


def test_code_of_the_project_leaves_no_bytecode_in_it(project):
    project.write(".ah/extensions/hub/extension.json", json.dumps({
        "id": "git.hub", "implements": "git", "run": "ext", "actions": ["file-url"],
        "gates": {"word": {"run": "gates/word.py", "format": "sarif"}}}))
    project.write(".ah/extensions/hub/gates/word.py", GATE)
    project.write(".ah/extensions/hub/gates/words.py", 'WORD = "Never"\n')
    project.write(".ah/extensions/hub/ext", ACTION).chmod(0o755)
    project.write(".ah/extensions/hub/words.py", 'WORD = "https://x"\n')
    project.config({"git": {"path": ".ah/extensions/hub"}})
    project.manifest("agents.fake", requires=["git.file-url"])
    project.commit("extension")
    assert "Never" in project.ah("gate", "git.hub/word").out
    called = project.ah("call", "git.file-url", input='{"path": "a.py"}', env={"AH_EXTENSION": "agents.fake"})
    assert "https://x" in called.out, called.err
    assert project.git("status", "--porcelain") == ""
