"""observability.alertmanager: alerts of the Alertmanager API v2."""

import pytest


def alert(fingerprint, state="active", **labels):
    """Alert the way GET /api/v2/alerts returns it."""
    return {
        "annotations": {"summary": "Checkout is slow"}, "endsAt": "2026-12-26T10:34:00.000Z", "fingerprint": fingerprint,
        "receivers": [{"name": "team"}], "startsAt": "2026-12-26T10:00:00.000Z", "updatedAt": "2026-12-26T10:30:00.000Z",
        "status": {"inhibitedBy": [], "mutedBy": [], "silencedBy": ["s1"] if state == "suppressed" else [], "state": state},
        "generatorURL": "http://prometheus/graph?g0.expr=up", "labels": {"alertname": "Slow", **labels}}


def found(source, **input):
    return [item["fingerprint"] for item in source.data(input)["alerts"]]


def test_all_alerts_are_the_active_ones(connect):
    alerts = [alert("a1", component="shop"), alert("b2", "suppressed"), alert("c3", "unprocessed")]
    source = connect("alertmanager", lambda path, asked: alerts)
    assert source.data({"environment": "", "alert": ""}) == {"alerts": [{
        "alert": "Slow/shop", "fingerprint": "a1", "labels": {"alertname": "Slow", "component": "shop"},
        "annotations": {"summary": "Checkout is slow"}, "startsAt": "2026-12-26T10:00:00.000Z", "status": "firing",
        "url": "http://prometheus/graph?g0.expr=up"}]}


# Задание CI получает ключ из поля alert и должно найти по нему те же алерты.
@pytest.mark.parametrize(("settings", "keys"), [
    ({}, ["Slow/shop", "Slow/shop", "Slow/-"]),
    ({"component": "service", "group": "queue"}, ["Slow/api/mail", "Slow/api", "Slow/-"])])
def test_key_of_an_alert_finds_every_alert_with_it(connect, settings, keys):
    alerts = [alert("a1", component="shop", service="api", queue="mail"), alert("b2", component="shop", service="api"), alert("c3")]
    source = connect("alertmanager", lambda path, asked: alerts, **settings)
    assert [item["alert"] for item in source.data({})["alerts"]] == keys
    for key in keys:
        assert found(source, alert=key) == [item["fingerprint"] for item, own in zip(alerts, keys, strict=True) if own == key]


def test_named_alert_is_found_even_when_silenced(connect):
    source = connect("alertmanager", lambda path, asked: [alert("a1", "suppressed")])
    assert found(source, alert="Slow/-") == ["a1"]


def test_alert_without_an_environment_belongs_to_every_one(connect):
    alerts = [alert("a1", environment="prod"), alert("b2", environment="stage"), alert("c3")]
    assert found(connect("alertmanager", lambda path, asked: alerts), environment="prod") == ["a1", "c3"]


def test_matchers_filter_alerts_at_the_product(connect):
    source = connect("alertmanager", lambda path, asked: [], prefix="/api/datasources/proxy/uid/am/")
    matchers = ['severity="critical"', 'team=~"a|b"']
    assert found(source, matchers=matchers) == []
    path, asked = source.request()
    assert path == "/api/datasources/proxy/uid/am/api/v2/alerts" and asked["filter"] == matchers
