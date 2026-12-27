"""ah-run.yml built from the triggers rows."""

import re
from collections.abc import Iterator, Mapping
from typing import Any

from core.api import config
from core.api.types import ApiError
from engine.api import workflows

from modules.cicd.types import Trigger

from ..api import client
from ..messages import msg
from .project import filled, template

_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_-]*")
_FORM = 25   # входов у workflow_dispatch
_STAGES = {"review": {"contents": "read", "issues": "read", "pull-requests": "read"}, "deploy": {"contents": "read"}}
_WRITES = {"contents": "write", "pull-requests": "write", "issues": "write"}
_WORKFLOWS = {
    "issue-dev": _WRITES, "reply": _WRITES, "diagnose": {"contents": "read", "issues": "write"},
    "release": {"contents": "write", "pull-requests": "write"},
}
_AUTHOR = {"NAME": "github-actions[bot]", "EMAIL": "41898282+github-actions[bot]@users.noreply.github.com"}
# Токен стоит только в GH_TOKEN, которого у процесса агента нет: в настройке git - имя переменной.
_GIT = {
    **{f"GIT_{role}_{name}": value for role in ("AUTHOR", "COMMITTER") for name, value in _AUTHOR.items()},
    "GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "credential.${{ github.server_url }}.helper",
    "GIT_CONFIG_VALUE_0": '!f() { echo username=x-access-token; echo "password=$GH_TOKEN"; }; f',
}
_EVENTS: dict[str, dict[str, Any]] = {
    "label": {"pull_request_target": {"types": ["labeled"]}},
    "mention": {"issue_comment": {"types": ["created"]}, "issues": {"types": ["opened"]}},
    "release": {"release": {"types": ["published"]}},
}


def triggers() -> Mapping[str, Trigger]:
    """Returns the rows by name."""
    found: Mapping[str, Trigger] = config.settings("cicd.github-actions").get("triggers") or {}
    return found


# Без строк файла нет.
def text() -> str | None:
    """Returns the content of ah-run.yml."""
    rows = triggers()
    if not rows:
        return None
    wrong = next((name for name in rows if not _NAME.fullmatch(name)), None)
    if wrong:
        raise ApiError(msg("github_row_name", wrong))
    asked = next((name for name, row in rows.items() if row["on"] == "mention" and row.get("stage") == "review"), None)
    if asked:
        raise ApiError(msg("github_row_review", asked))
    head, block = template("files/ah-run.yml").split("#: {{#rows}}\n")
    block = block.partition("#: {{/rows}}")[0]
    runs_on = config.settings("cicd.github-actions")["runsOn"]
    return filled(head, {"on": _events(rows)}) + "".join(filled(block, {
        "row": name, "queue": "max" if client.is_cloud() else None, "if": '"' + _condition(name, row).replace("\\", "\\\\").replace('"', '\\"') + '"', "runsOn": runs_on,
        "environment": protection(row), "permissions": _permissions(name, row), "env": {**_secrets(row), **_GIT}}) for name, row in rows.items())


def protection(row: Trigger) -> str | None:
    """Returns the protected environment of a row."""
    name = row.get("environment")
    found: str | None = config.get(f"environments.{name}.protection") if name else None
    return found


def mentions() -> list[str]:
    """Returns how a comment calls the agents of the project."""
    return [data["capabilities"]["mention"] for data in config.extensions("agents").values()]


def _events(rows: Mapping[str, Trigger]) -> dict[str, Any]:
    found: dict[str, Any] = {}
    for row in rows.values():
        found |= _EVENTS.get(row["on"], {})
    if crons := list(dict.fromkeys(_cron(row) for row in rows.values() if row["on"] == "schedule")):
        found["schedule"] = [{"cron": cron} for cron in crons]
    return {**found, "workflow_dispatch": {"inputs": _form(rows)}}


def _condition(name: str, row: Trigger) -> str:
    """Returns the condition of the job of a row."""
    ways = [f"github.event_name == 'workflow_dispatch' && fromJSON(inputs.ah-dispatch || '{{}}').row == '{name}'"]
    if row["on"] == "label":
        ways.append(f"github.event_name == 'pull_request_target' && github.event.label.name == {_quoted(row['label'])}")
    elif row["on"] == "mention":
        ways += [f"(github.event_name == 'issue_comment' || github.event_name == 'issues') && "
                 f"contains(github.event.comment.body || github.event.issue.body, {_quoted(mention)})" for mention in mentions()]
    elif row["on"] == "schedule":
        ways.append(f"github.event_name == 'schedule' && github.event.schedule == {_quoted(_cron(row))}")
    elif row["on"] == "manual":
        ways.append(f"github.event_name == 'workflow_dispatch' && inputs.ah-dispatch == '' && inputs.ah-row == '{name}'")
    elif row["on"] == "release":
        ways.append("github.event_name == 'release'")
    return " || ".join(f"({way})" for way in ways)


def _permissions(name: str, row: Trigger) -> dict[str, str]:
    return _STAGES.get(row.get("stage", "")) or _WORKFLOWS.get(row.get("workflow", name)) or {"contents": "read"}


# Проверяющему токен записи не дают, даже если под другим именем настройки его просит и другое расширение. Задачу и PR
# он читает токеном задания.
def _secrets(row: Trigger) -> dict[str, str]:
    """Returns the secrets of a row by the names of their variables."""
    found = {str(setting["env"]): f"${{{{ secrets.{setting['env']} }}}}" for _, setting in _declared()}
    if row.get("stage") == "review":
        found |= {str(setting["env"]): "${{ github.token }}" for name, setting in _declared("git") if name != "commentToken"}
    return dict(sorted(found.items()))


def _cron(row: Trigger) -> str:
    return str(row.get("cron") or config.settings("cicd.github-actions")["schedule"])


# Умолчаний в форме нет: пришедшее из нее значение сильнее умолчания проекта.
def _form(rows: Mapping[str, Trigger]) -> dict[str, Any]:
    """Returns the inputs of a job started by a person or by the dispatch action."""
    form: dict[str, Any] = {"ah-dispatch": {"description": "Set by the kit, leave it empty", "type": "string"}}
    hand = {name: row for name, row in rows.items() if row["on"] == "manual"}
    if hand:
        form["ah-row"] = {"description": "Row of cicd.triggers", "type": "choice", "options": list(hand)}
    for name, row in hand.items():
        workflow = row.get("workflow", name)
        declared = workflows.declared().get(workflow, {}).get("inputs", {})
        for key in sorted(workflows.inputs(workflow, row.get("stage")) - row.get("with", {}).keys()):
            form.setdefault(key, _field(declared.get(key, {})))
    if len(form) > _FORM:
        raise ApiError(msg("github_form_long", len(form), _FORM))
    return form


def _quoted(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def _declared(*sections: str) -> Iterator[tuple[str, Mapping[str, Any]]]:
    """Iterates over secret settings of enabled extensions."""
    for section in sections or sorted({key.partition(".")[0] for key in config.effective()}):
        for extension in config.extensions(section).values():
            yield from ((name, setting) for name, setting in extension.get("settings", {}).items() if setting.get("secret"))


def _field(declared: Mapping[str, Any]) -> dict[str, Any]:
    about = {"description": declared["description"]} if "description" in declared else {}
    options = declared.get("enum") or (["true", "false"] if declared.get("type") == "boolean" else [])
    return {**about, "type": "choice", "options": ["", *(option for option in options if option)]} if options else {**about, "type": "string"}
