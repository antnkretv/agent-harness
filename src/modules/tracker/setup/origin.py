"""Server of origin as the address of a tracker."""

from urllib.parse import urlsplit

from core.api import InitIn, process


# Токен своего сервера не должен уйти на общий. Адрес git пишет в конфиг по тому же origin.
def server(i: InitIn, product: str, public: str) -> str:
    """Returns the server of origin when it runs the product, otherwise the public one."""
    origin = str(i["detected"].get("origin", ""))
    parts = urlsplit(origin if "://" in origin else f"ssh://{origin.replace(':', '/', 1)}")
    address = parts.netloc.rpartition("@")[2]
    if ":" not in origin or not address or product not in i["detected"].get("extensions", {}).get("git", []):
        return public
    if parts.scheme.startswith("http"):
        return f"{parts.scheme}://{address}"
    # Вторую учетную запись общего сервера держат под именем вида github.com-work.
    known = process.run(["ssh", "-G", "--", address.partition(":")[0]])["output"].splitlines()
    host = next((line.partition(" ")[2] for line in known if line.startswith("hostname ")), "")
    return public if f".{host}".endswith(f".{urlsplit(public).hostname}") else f"https://{parts.hostname}"
