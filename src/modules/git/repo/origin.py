"""Address of origin and the server it names."""

from urllib.parse import urlsplit

from core.api import config, process
from core.api.types import ApiError

from ..messages import msg


def address() -> str:
    """Returns the address of origin, empty without it."""
    done = process.run(["git", "remote", "get-url", "origin"])
    return done["output"].strip() if done["exitCode"] == 0 else ""


# Токен своего сервера не должен уйти на общий. Сервер и репозиторий, которые назвал человек, сильнее origin: у ssh и
# сайта сервера бывают разные имена.
def require_server(origin: str, url: str, setting: str) -> None:
    """Refuses a server that is not the one of origin, setting is the one that names the repository."""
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
    web = parts.scheme.startswith("http")
    if _same(parts.hostname, url) or not web and _same(_behind_alias(parts.netloc.rpartition("@")[2].partition(":")[0]), url):
        return url
    return f"{parts.scheme}://{parts.netloc.rpartition('@')[2]}" if web else f"https://{parts.hostname}"


def _same(host: str, url: str) -> bool:
    return f".{host}".endswith(f".{(urlsplit(url).hostname or '').removeprefix('www.')}")


# Вторую учетную запись на том же сервере держат под именем вида github.com-work. За именем бывает и внутренний адрес,
# поэтому оно только подтверждает сервер. Сети ssh -G не касается.
def _behind_alias(name: str) -> str:
    """Returns the host the ssh settings give for a name, empty without them."""
    done = process.run(["ssh", "-G", "--", name])
    return next((line.partition(" ")[2] for line in done["output"].splitlines() if line.startswith("hostname ")), "")


def _url_given() -> bool:
    return config.source("git.url")["source"] != "default"
