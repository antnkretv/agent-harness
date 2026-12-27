"""Branches, tags, files and setup of the repository."""

import base64
from urllib.parse import quote, urlencode

from core.api import ActionResult, Finding, InitIn, InitOut, config
from core.api.types import ApiError, Empty
from modules.git.repo import message, origin
from modules.git.types import CreateBranchIn, CreateTagIn, FileUrlIn, FileUrlOut, WriteFileIn, WriteFileOut

from ..hosting.client import Client, segment
from ..messages import msg


def create_branch(i: CreateBranchIn) -> ActionResult[Empty]:
    client = Client()
    if not client.find(f"/git/ref/heads/{quote(i['name'])}"):
        client.call("POST", "/git/refs", {"ref": f"refs/heads/{i['name']}", "sha": i["sha"]})
    return {"status": "success", "data": {}}


def create_tag(i: CreateTagIn) -> ActionResult[Empty]:
    client, name, sha = Client(), i["name"], i["sha"]
    known = client.find(f"/git/ref/tags/{quote(name)}")
    if known:
        there = known["object"]
        if there["type"] == "tag":   # тег с сообщением указывает на свой объект
            there = client.call("GET", f"/git/tags/{there['sha']}")["object"]
        if there["sha"] != sha:
            raise ApiError(msg("github_tag_taken", name, there["sha"], sha))
        return {"status": "success", "data": {}}
    if message := i.get("message"):
        sha = client.call("POST", "/git/tags", {"tag": name, "message": message, "object": sha, "type": "commit"})["sha"]
    client.call("POST", "/git/refs", {"ref": f"refs/tags/{name}", "sha": sha})
    return {"status": "success", "data": {}}


def write_file(i: WriteFileIn) -> ActionResult[WriteFileOut]:
    client, branch, path = Client(), i["branch"], quote(i["path"])
    content = i["content"].encode()
    known = client.find(f"/contents/{path}?{urlencode({'ref': branch})}")
    if known is not None and not isinstance(known, dict):
        raise ApiError(msg("github_not_file", i["path"], branch))
    if known and base64.b64decode(known["content"]) == content:
        [last] = client.call("GET", f"/commits?{urlencode({'sha': branch, 'path': i['path'], 'per_page': 1})}")
        return {"status": "success", "data": {"commit": last["sha"]}}
    made = client.call("PUT", f"/contents/{path}", {
        "branch": branch, "message": message.whole(i["message"], branch), "content": base64.b64encode(content).decode(),
        **({"sha": known["sha"]} if known else {})})
    return {"status": "success", "data": {"commit": made["commit"]["sha"]}}


def file_url(i: FileUrlIn) -> ActionResult[FileUrlOut]:
    client = Client()
    ref = i.get("ref") or config.get("base") or "HEAD"
    line = f"?plain=1#L{i['line']}" if "line" in i else ""   # готовую страницу Markdown GitHub показывает без строк
    return {"status": "success", "data": {"url": f"{client.url}/{client.repo}/blob/{quote(ref)}/{quote(i['path'])}{line}"}}


# В режиме local установка ничего не меняет у команды.
def init(i: InitIn) -> ActionResult[InitOut]:
    findings: list[Finding] = []
    settings = config.settings("git.github")
    found = origin.server_setting(str(i["detected"].get("origin", "")), settings["url"])
    if i["mode"] == "project" and settings.get("token"):
        label = settings["label"]
        try:
            client = Client(url=found.get("url", ""))
            if not client.find(f"/labels/{segment(label)}"):
                client.call("POST", "/labels", {"name": label, "description": "agent-harness"})
        except ApiError as error:
            findings.append({"ruleId": "git.github/init", "level": "note", "message": {"text": msg("github_label_absent", label, error)}})
    return {"status": "success", "data": {"questions": [], "files": [], "findings": findings, "config": found}}
