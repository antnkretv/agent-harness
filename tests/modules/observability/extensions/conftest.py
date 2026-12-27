"""Built-in sources of the observability module against a server in place of the product."""

import json
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import parse_qs, urlsplit

import pytest

from tests.conftest import Project, Result

CALLER = "agents.fake"
WINDOW = {"start": "2026-12-26T10:00:00Z", "end": "2026-12-26T11:00:00Z"}


@dataclass
class Source:
    """One enabled source and the requests its product received."""

    project: Project
    action: str
    received: list[tuple[Any, ...]]
    token: Mapping[str, str] = field(default_factory=lambda: {"OBSERVABILITY_TOKEN": "t0ken"})

    def ask(self, input: Mapping[str, Any]) -> Result:
        return self.project.ah("call", f"observability.{self.action}", input=json.dumps(input),
                               env={"AH_EXTENSION": CALLER, **self.token})

    def data(self, input: Mapping[str, Any]) -> dict[str, Any]:
        result = self.ask(input)
        assert result.code == 0, result.err
        found: dict[str, Any] = json.loads(result.out)["data"]
        return found

    def query(self, **input: Any) -> dict[str, Any]:
        return self.data({**WINDOW, **input})

    def request(self) -> tuple[str, dict[str, list[str]]]:
        """Path and parameters of the only request."""
        [(method, address, headers, _)] = self.received
        assert (method, headers["Authorization"]) == ("GET", "Bearer t0ken")
        address = urlsplit(address)
        return address.path, parse_qs(address.query)


@pytest.fixture
def connect(project: Project, product: Callable[..., Any]) -> Callable[..., Source]:
    """Enables a source on a product whose answer(path, parameters) is JSON, or a code and a text of a refusal."""
    def start(name: str, answer: Callable[[str, dict[str, list[str]]], Any], prefix: str = "",
              **settings: str) -> Source:
        def reply(method: str, address: str, headers: Mapping[str, str], body: bytes) -> tuple[int, dict[str, str], bytes]:
            split = urlsplit(address)
            found = answer(split.path, parse_qs(split.query))
            status, text = found if isinstance(found, tuple) else (200, json.dumps(found))
            return status, {"Content-Type": "application/json"}, text.encode()

        url, received = product(reply)
        project.manifest(CALLER, requires=["observability.alerts", "observability.query"])
        project.config({"observability": [{"use": name, "url": url + prefix, **settings}]})
        return Source(project, "alerts" if name == "alertmanager" else "query", received)

    return start
