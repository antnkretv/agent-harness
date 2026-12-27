"""Address of origin and the server it names."""

from urllib.parse import urlsplit

from core.api import config, process
from core.api.types import ApiError

from ..messages import msg


def address() -> str:
    """Returns the address of origin, empty without it."""
    done = process.run(["git", "remote", "get-url", "origin"])
    return done["output"].strip() if done["exitCode"] == 0 else ""


# Токен своего сервера не должен уйти на общий. Сервер и репозиторий, которые назвал человек, сильнее origin: в нем бывает
# имя хоста из настроек ssh.
def require_server(origin: str, url: str, setting: str) -> None:
    """Refuses a server that is not the one of origin; setting names the repository on it."""
    there = _server(origin, url)
    if there not in ("", url) and not (config.get(f"git.{setting}") and _url_given()):
        raise ApiError(msg("server_differs", there, url, setting))


def server_setting(origin: str, url: str) -> dict[str, str]:
    """Returns the setting url for ah init to write, empty when it needs no change."""
    there = _server(origin, url)
    return {"url": there} if there not in ("", url) and not _url_given() else {}


# ssh.github.com и altssh.gitlab.com - те же серверы. Адрес бывает URL и вида git@host:path, у пути в файловой системе
# сервера нет.
def _server(origin: str, url: str) -> str:
    """Returns the server of a repository address: url or the one it differs from, empty without a server."""
    parts = urlsplit(origin if "://" in origin else f"ssh://{origin.replace(':', '/', 1)}" if ":" in origin else "")
    if not parts.hostname:
        return ""
    if f".{parts.hostname}".endswith(f".{(urlsplit(url).hostname or '').removeprefix('www.')}"):
        return url
    return f"{parts.scheme}://{parts.netloc.rpartition('@')[2]}" if parts.scheme.startswith("http") else f"https://{parts.hostname}"


def _url_given() -> bool:
    return config.source("git.url")["source"] != "default"
