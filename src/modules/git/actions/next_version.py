"""git.next-version: counts the version of a release."""

import re
from typing import NamedTuple

from core.api import ActionResult
from core.api.types import ActionFailure, ApiError

from ..messages import msg
from ..repo import history, local, refs, version
from ..types import NextVersionIn, NextVersionOut


class _Last(NamedTuple):
    number: tuple[int, ...]
    sha: str


def next_version(i: NextVersionIn) -> ActionResult[NextVersionOut]:
    local.fetch()
    tags, given = _tags(), i.get("version")
    if i["kind"] == "prerelease":
        counted, sha = _prerelease(tags, i.get("branch"))
        number = given or counted
        taken = tags.get(f"v{number}") not in (None, sha)
    else:
        last = _last(tags)
        if last and not local.commit(last.sha):   # тег на коммите, которого нет ни в одной ветке
            local.git("fetch", "--quiet", "origin", "tag", "v{}.{}.{}".format(*last.number))
        # Имени выпускной ветки у модуля нет, последний выпуск на ней называет тег.
        if i["kind"] == "hotfix":
            if last is None:
                raise ApiError(msg("hotfix_none"))
            sha = last.sha
        else:
            sha = local.at_origin(local.base_branch())
        if given:
            number = given
        elif last:
            number = _following(i, last, sha)
        else:
            return _failure(msg("release_none", "--version"))
        taken = f"v{number}" in tags
    if taken:
        return _failure(msg("tag_taken", f"v{number}"))
    source = sha
    if i["kind"] != "prerelease":
        branch = refs.render(f"{i['kind']}-branch", {"Version": number})
        source = local.remote(branch) or sha   # файл версии могли поправить в ветке выпуска
        if i["kind"] == "hotfix" and local.attempt("diff", "--quiet", sha, source)[0]:
            return _failure(msg("hotfix_no_fix", branch))
    data: NextVersionOut = {"version": number, "tag": f"v{number}", "fromSha": sha}
    if file := i.get("versionFile"):
        text = local.raw("show", f"{source}:{file}")
        # Вывод git уже раскодирован: байты не в UTF-8 стали этим же символом.
        if "\ufffd" in text:
            raise ApiError(msg("version_unsure", file))
        data["content"] = version.replaced(text, file, i.get("versionField", ""), number)
    return {"status": "success", "data": data}


def _tags() -> dict[str, str]:
    """Returns the commits of version tags at origin."""
    found: dict[str, str] = {}
    for line in local.git("ls-remote", "--tags", "origin", "v*").splitlines():
        sha, _, ref = line.partition("\t")
        # У тега с сообщением коммит стоит в следующей строке, с ^{}.
        found[ref.removeprefix("refs/tags/").removesuffix("^{}")] = sha
    return found


def _prerelease(tags: dict[str, str], given: str | None) -> tuple[str, str]:
    """Returns the prerelease of a branch, the current one by default, the same one for the same head."""
    branch = given or local.current()
    ref = refs.parse("branch", branch)
    if not ref["valid"] or ref["template"] not in ("release-branch", "hotfix-branch"):
        raise ApiError(msg("release_branch_none", branch or "HEAD", "--branch"))
    sha, start = local.remote(branch) or local.head_of(branch), f"v{ref['version']}-rc."
    made = {int(tag.removeprefix(start)): commit for tag, commit in tags.items() if re.fullmatch(re.escape(start) + r"\d+", tag)}
    number = next((number for number, commit in made.items() if commit == sha), max(made, default=0) + 1)
    return f"{ref['version']}-rc.{number}", sha


def _last(tags: dict[str, str]) -> _Last | None:
    """Returns the last release."""
    found = [_Last(tuple(map(int, match.groups())), sha) for tag, sha in tags.items()
             if (match := re.fullmatch(r"v(\d+)\.(\d+)\.(\d+)", tag))]
    return max(found, default=None)


def _following(i: NextVersionIn, last: _Last, sha: str) -> str:
    """Returns the version after the last release."""
    major, minor, patch = last.number
    if i["kind"] == "release":
        titles = [text.partition("\n")[0] for _, text in history.texts(sha, last.sha)]
        if any(ref["valid"] and ref["template"] == "commit-title" and ref["type"] == "feat"
               for ref in (refs.parse("commit-title", title) for title in titles)):
            return f"{major}.{minor + 1}.0"
    return f"{major}.{minor}.{patch + 1}"


# С находкой запуск кончается, а с error он предложил бы повторить тот же шаг.
def _failure(text: str) -> ActionFailure:
    return {"status": "failure", "findings": [{"ruleId": "git/next-version", "message": {"text": text}}]}
