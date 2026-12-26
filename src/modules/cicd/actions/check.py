"""cicd.check: gates with the label ci over the diff of a PR."""

from core.api import ActionResult, Finding, GateResult, config, gates
from core.api.types import ApiError, Empty

from ..jobs import apps
from ..jobs.calls import ask
from ..jobs.label import labelled
from ..types import CheckOut, JobContext

_ADVICE = ("note", "none")   # уровни SARIF, с которыми находка - совет


def check(i: Empty) -> ActionResult[CheckOut]:
    job: JobContext = ask("cicd.context", {})
    if not labelled(job):
        return {"status": "success", "data": {"skipped": True, "findings": []}}
    if _has_gates():
        apps.prepare()
    results = gates.run(on="ci", base=job["base"])
    failed = [result["findings"] for result in results if result["status"] == "failure"]
    findings = [finding for found in failed for finding in found]
    notes = _annotate(results, findings)
    causes = [f"{result['gate']}: {result['cause']}" for result in results if result["status"] == "error"]
    if causes:
        causes += [f"{found['ruleId']}: {found['message']['text']}" for found in [*findings, *notes]]
        raise ApiError("; ".join(causes))
    # Гейт на Python может отказать без находок: это не совет.
    if any(not found or any(finding.get("level") not in _ADVICE for finding in found) for found in failed):
        return {"status": "failure", "findings": [*findings, *notes]}
    return {"status": "success", "data": {"skipped": False, "findings": [*findings, *notes]}}


def _has_gates() -> bool:
    """Tells whether a gate has the label ci."""
    labels = [entry.get("on", []) for entry in (config.get("checks") or {}).values() if isinstance(entry, dict)]
    return any("ci" in ([on] if isinstance(on, str) else on) for on in labels)


# Итог проверки - код выхода, поэтому задание без права на аннотации он не меняет.
def _annotate(results: list[GateResult], findings: list[Finding]) -> list[Finding]:
    """Shows findings in the CI system and returns advice when it cannot."""
    summary = "\n".join(f"- {result['gate']}: {result['status']}" for result in results)
    try:
        ask("cicd.annotate", {"findings": findings, "summary": summary})
    except ApiError as error:
        return [{"ruleId": "cicd/annotate", "level": "note", "message": {"text": str(error)}}]
    return []
