"""ah-run.yml built from the triggers rows."""

import re
from collections.abc import Mapping
from typing import Any

from core.api import config
from core.api.types import ApiError
from engine.api import workflows

from modules.cicd.types import Trigger

from ..messages import msg
from .project import filled, template

RUN_FILE = ".gitlab/ci/ah-run.yml"

_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_-]*")


def triggers() -> Mapping[str, Trigger]:
    """Returns the rows by name."""
    found: Mapping[str, Trigger] = config.settings("cicd.gitlab-ci").get("triggers") or {}
    return found


# Без строк файла нет.
def text() -> str | None:
    """Returns the content of ah-run.yml."""
    rows = triggers()
    if not rows:
        return None
    wrong = next((name for name in rows if not _NAME.fullmatch(name)), None)
    if wrong:
        raise ApiError(msg("gitlab_row_name", wrong))
    asked = next((name for name, row in rows.items() if row["on"] == "mention" and row.get("stage") == "review"), None)
    if asked:
        raise ApiError(msg("gitlab_row_review", asked))
    head, block = template("files/ah-run.yml").split("#: {{#rows}}\n")
    block = block.partition("#: {{/rows}}")[0]
    return filled(head, {"image": config.settings("cicd.gitlab-ci")["image"], "form": _form()}) + "".join(filled(block, {
        "row": name, "source": _source(name, row), "protection": _protection(row),
        "env": _review_env() if row.get("stage") == "review" else ""}) for name, row in rows.items())


def cron(row: Trigger) -> str:
    """Returns the cron of a schedule row."""
    return str(row.get("cron") or config.settings("cicd.gitlab-ci")["schedule"])


def typed(env: Mapping[str, str]) -> dict[str, str]:
    """Returns the inputs a person typed into the form."""
    return {name: env[key] for name in _typed() if env.get(key := _variable(name))}


# Проверяющему токен записи не дают: на его месте токен комментариев, прочие секреты git сняты.
def _review_env() -> str:
    """Returns the command that starts a review without the write token of the git server."""
    secrets = {name: setting["env"] for extension in config.extensions("git").values()
               for name, setting in extension.get("settings", {}).items() if setting.get("secret")}
    comment, write = secrets.pop("commentToken", None), secrets.get("token")
    if comment and write:
        del secrets["token"]
    parts = [*(f"-u {name}" for name in sorted(secrets.values())), *([f'{write}="${comment}"'] if comment and write else [])]
    return f"env {' '.join(parts)} " if parts else ""


# Умолчаний в форме нет: пришедшее из нее значение сильнее умолчания проекта.
def _form() -> dict[str, Any] | None:
    """Returns variables of the form that starts manual rows."""
    hand = [name for name, row in triggers().items() if row["on"] == "manual"]
    if not hand:
        return None
    form = {"AH_ROW": {"value": "", "options": ["", *hand], "description": "Row of cicd.triggers"}}
    for name, declared in _typed().items():
        options = declared.get("enum") or (["true", "false"] if declared.get("type") == "boolean" else [])
        form[_variable(name)] = {"value": "", "description": declared.get("description", name),
                                 **({"options": ["", *(option for option in options if option)]} if options else {})}
    return form


def _source(name: str, row: Trigger) -> str | None:
    """Returns the condition of the event of a row."""
    if row["on"] in ("label", "mention"):
        return '$CI_PIPELINE_SOURCE == "trigger"'
    if row["on"] in ("schedule", "manual"):
        return f'$CI_PIPELINE_SOURCE == "{"schedule" if row["on"] == "schedule" else "web"}" && $AH_ROW == "{name}"'
    return '$CI_PIPELINE_SOURCE == "push" && $CI_COMMIT_TAG' if row["on"] == "release" else None


def _protection(row: Trigger) -> str | None:
    name = row.get("environment")
    found: str | None = config.get(f"environments.{name}.protection") if name else None
    return found


def _typed() -> dict[str, Mapping[str, Any]]:
    """Returns declarations of the inputs manual rows take."""
    found: dict[str, Mapping[str, Any]] = {}
    for name, row in triggers().items():
        if row["on"] == "manual":
            workflow = row.get("workflow", name)
            declared = workflows.declared().get(workflow, {}).get("inputs", {})
            for key in sorted(workflows.inputs(workflow, row.get("stage")) - row.get("with", {}).keys()):
                found.setdefault(key, declared.get(key, {}))
    return found


def _variable(name: str) -> str:
    return f"AH_INPUT_{name.upper().replace('-', '_')}"
