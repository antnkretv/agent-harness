"""Tools of the server of an environment."""

from collections.abc import Mapping
from typing import Any


def _tool(description: str, required: tuple[str, ...] = (), **properties: Mapping[str, Any]) -> dict[str, Any]:
    return {"description": description, "annotations": {"readOnlyHint": True, "destructiveHint": False},
            "inputSchema": {"type": "object", "properties": properties, "required": list(required), "additionalProperties": False}}


def _text(description: str, *values: str) -> dict[str, Any]:
    return {"type": "string", "description": description} | ({"enum": list(values)} if values else {})


TOOLS: dict[str, dict[str, Any]] = {
    "repository_read": _tool(
        "Read a file of the deployed repository or list its paths",
        path=_text("File to read; without it paths are listed"), prefix=_text("Start of the listed paths")),
    "telemetry_read": _tool(
        "Query metrics, logs or traces", ("signal", "op", "start", "end"),
        signal=_text("Kind of telemetry", "metrics", "logs", "traces"),
        op=_text("query needs expr, trace needs traceId", "query", "labels", "trace"),
        expr=_text("PromQL, LogQL or TraceQL"), traceId=_text("Trace id"),
        start=_text("Start of the window, RFC 3339"), end=_text("End of the window, RFC 3339"),
        limit={"type": "integer", "description": "Most lines of the answer"}),
    "stand_status": _tool(
        "Read the state of the host, its workloads or backups",
        section=_text("Part of the state", "host_status", "workloads", "backup_status")),
    "workload_logs": _tool(
        "Read logs of a container or a pod", ("kind", "target"),
        kind=_text("Where the workload runs", "docker", "kubernetes"), target=_text("Name of the container or the pod"),
        namespace=_text("Kubernetes namespace"), container=_text("Container of the pod"),
        lines=_text("Number of last lines"), since=_text("Age of the oldest line, such as 30m or 1h"),
        previous=_text("Logs of the previous container of the pod", "true", "false")),
    "read_result": _tool(
        "Read the next part of a long answer", ("result_id",),
        result_id=_text("Id from the answer"), offset=_text("Number of the first character")),
}
