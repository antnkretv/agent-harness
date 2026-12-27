"""observability.alertmanager: alerts of the Alertmanager API v2."""


def alert(fingerprint, state="active"):
    """Alert the way GET /api/v2/alerts returns it."""
    return {
        "annotations": {"summary": "Checkout is slow"}, "endsAt": "2026-12-26T10:34:00.000Z", "fingerprint": fingerprint,
        "receivers": [{"name": "team"}], "startsAt": "2026-12-26T10:00:00.000Z", "updatedAt": "2026-12-26T10:30:00.000Z",
        "status": {"inhibitedBy": [], "mutedBy": [], "silencedBy": ["s1"] if state == "suppressed" else [], "state": state},
        "generatorURL": "http://prometheus/graph?g0.expr=up", "labels": {"alertname": "SlowCheckout", "severity": "critical"}}


ALERTS = [alert("a1"), alert("b2", "suppressed"), alert("c3", "unprocessed")]


def test_all_alerts_are_the_active_ones(connect):
    source = connect("alertmanager", lambda path, asked: ALERTS)
    assert source.data({"environment": "", "alert": ""}) == {"alerts": [{
        "fingerprint": "a1", "labels": {"alertname": "SlowCheckout", "severity": "critical"},
        "annotations": {"summary": "Checkout is slow"}, "startsAt": "2026-12-26T10:00:00.000Z", "status": "firing",
        "url": "http://prometheus/graph?g0.expr=up"}]}


def test_named_alert_is_found_even_when_silenced(connect):
    source = connect("alertmanager", lambda path, asked: ALERTS)
    assert [found["fingerprint"] for found in source.data({"alert": "b2"})["alerts"]] == ["b2"]


def test_environment_and_matchers_filter_alerts_at_the_product(connect):
    source = connect("alertmanager", lambda path, asked: [], prefix="/api/datasources/proxy/uid/am/")
    assert source.data({"environment": "prod", "matchers": ['severity="critical"']}) == {"alerts": []}
    path, asked = source.request()
    assert path == "/api/datasources/proxy/uid/am/api/v2/alerts"
    assert sorted(asked["filter"]) == ['environment="prod"', 'severity="critical"']
