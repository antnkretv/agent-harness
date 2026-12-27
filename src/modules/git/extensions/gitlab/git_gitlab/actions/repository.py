"""Branches, tags, files and setup of the project."""

import base64
from urllib.parse import quote, urlencode

from core.api import ActionResult, Finding, InitIn, InitOut, config
from core.api.types import ApiError, Empty
from modules.git.repo import message
from modules.git.types import CreateBranchIn, CreateTagIn, FileUrlIn, FileUrlOut, WriteFileIn, WriteFileOut

from ..hosting.client import Client, segment, server_of
from ..messages import msg


def create_branch(i: CreateBranchIn) -> ActionResult[Empty]:
    client = Client()
    if not client.find(f"/repository/branches/{segment(i['name'])}"):
        client.call("POST", "/repository/branches", {"branch": i["name"], "ref": i["sha"]})
    return {"status": "success", "data": {}}


def create_tag(i: CreateTagIn) -> ActionResult[Empty]:
    client, name, sha = Client(), i["name"], i["sha"]
    known = client.find(f"/repository/tags/{segment(name)}")
    if not known:
        client.call("POST", "/repository/tags", {"tag_name": name, "ref": sha, "message": i.get("message", "")})
    elif known["commit"]["id"] != sha:
        raise ApiError(msg("gitlab_tag_taken", name, known["commit"]["id"], sha))
    return {"status": "success", "data": {}}


def write_file(i: WriteFileIn) -> ActionResult[WriteFileOut]:
    client, branch = Client(), i["branch"]
    known = client.find(f"/repository/files/{segment(i['path'])}?{urlencode({'ref': branch})}")
    if known and base64.b64decode(known["content"]) == i["content"].encode():
        return {"status": "success", "data": {"commit": known["last_commit_id"]}}
    made = client.call("POST", "/repository/commits", {"branch": branch, "commit_message": message.whole(i["message"], branch), "actions": [
        {"action": "update" if known else "create", "file_path": i["path"], "content": i["content"]}]})
    return {"status": "success", "data": {"commit": made["id"]}}


def file_url(i: FileUrlIn) -> ActionResult[FileUrlOut]:
    client = Client()
    ref = i.get("ref") or config.get("base") or "HEAD"
    line = f"#L{i['line']}" if "line" in i else ""
    return {"status": "success", "data": {"url": f"{client.url}/{client.project}/-/blob/{quote(ref)}/{quote(i['path'])}{line}"}}


# В режиме local установка ничего не меняет у команды.
def init(i: InitIn) -> ActionResult[InitOut]:
    findings: list[Finding] = []
    settings = config.settings("git.gitlab")
    server = server_of(str(i["detected"].get("origin", "")), settings["url"])
    found = {"url": server} if server not in ("", settings["url"]) and config.source("git.url")["source"] == "default" else {}
    if i["mode"] == "project" and settings.get("token"):
        label = settings["label"]
        try:
            client = Client(url=found.get("url", ""))
            if not client.find(f"/labels/{segment(label)}"):
                client.call("POST", "/labels", {"name": label, "color": "#428BCA", "description": "agent-harness"})
        except ApiError as error:
            findings.append({"ruleId": "git.gitlab/init", "level": "note", "message": {"text": msg("gitlab_label_absent", label, error)}})
    return {"status": "success", "data": {"questions": [], "files": [], "findings": findings, "config": found}}
