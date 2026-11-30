from __future__ import annotations

from abm_server.observability import METRICS, MetricsRegistry


def test_registry_renders_prometheus_text() -> None:
    registry = MetricsRegistry()
    registry.inc("abm_test_calls", labels={"tool": "x"})
    registry.inc("abm_test_calls", 2)
    registry.set_gauge("abm_test_connections", 3)
    registry.observe("abm_test_duration", 0.5)
    text = registry.render()
    assert 'abm_test_calls_total{tool="x"} 1' in text
    assert "abm_test_calls_total 2" in text
    assert "abm_test_connections 3" in text
    assert "abm_test_duration_seconds_sum" in text
    assert "abm_test_duration_seconds_count" in text


def test_metrics_endpoint(client) -> None:
    METRICS.inc("abm_test_endpoint")
    response = client.get("/metrics")
    assert response.status_code == 200
    assert "text/plain" in response.headers["content-type"]
    assert "abm_test_endpoint_total" in response.text
