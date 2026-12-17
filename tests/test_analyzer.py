import pytest

from modules.analyzer import ResourceAnalyzer, parse_cpu, parse_memory
from modules.k8s_client import KubernetesClient
from modules.prometheus_collector import PrometheusCollector


def test_parse_cpu_units():
    assert parse_cpu("500m") == pytest.approx(0.5)
    assert parse_cpu("2") == pytest.approx(2.0)
    assert parse_cpu("250000u") == pytest.approx(0.25)
    assert parse_cpu("100000000n") == pytest.approx(0.1)
    assert parse_cpu("0") == 0.0
    assert parse_cpu("") == 0.0
    assert parse_cpu(None) == 0.0


def test_parse_memory_units():
    assert parse_memory("512Mi") == pytest.approx(512 * 1024**2)
    assert parse_memory("2Gi") == pytest.approx(2 * 1024**3)
    assert parse_memory("1Ti") == pytest.approx(1024**4)
    assert parse_memory("1024Ki") == pytest.approx(1024 * 1024)
    assert parse_memory("500M") == pytest.approx(500 * 1000**2)
    assert parse_memory("0") == 0.0
    assert parse_memory("invalid") == 0.0


def test_metric_matching_is_namespace_scoped():
    metrics = {
        "production/api-server": 0.25,
        "staging/api-server-staging": 0.03,
    }
    assert ResourceAnalyzer._find_metric("production", "api-server-7d9f8b-x4k2p", metrics) == pytest.approx(0.25)
    assert ResourceAnalyzer._find_metric("staging", "api-server-staging-5b6d8c-q1l9x", metrics) == pytest.approx(0.03)
    assert ResourceAnalyzer._find_metric("development", "api-server-7d9f8b-x4k2p", metrics) == 0.0


def test_multi_container_aggregation_and_risk_detection():
    k8s = KubernetesClient(demo_mode=True)
    prom = PrometheusCollector(demo_mode=True)
    analysis = ResourceAnalyzer(k8s, prom).analyze()

    pods_by_name = {p["name"]: p for p in analysis["pods"]}

    # Multi-container pod: 400m + 100m = 0.5 CPU, 1Gi + 128Mi memory
    redis_pod = pods_by_name["cache-redis-7a9c4b-p5n2j"]
    assert redis_pod["container_count"] == 2
    assert redis_pod["cpu_request"] == pytest.approx(0.5)
    assert redis_pod["memory_request"] == pytest.approx((1024 + 128) * 1024**2)

    # Saturated pod triggers throttling_risk & oom_risk
    worker_pod = pods_by_name["checkout-worker-6d4e2a-t8m4r"]
    assert "throttling_risk" in worker_pod["issues"]
    assert "oom_risk" in worker_pod["issues"]

    # BestEffort pod triggers missing_requests
    legacy_pod = pods_by_name["legacy-worker-7c2d1f-r8q3z"]
    assert "missing_requests" in legacy_pod["issues"]

    # Cluster metrics are realistic (not 100% wasted)
    cluster = analysis["cluster"]
    assert 0 < cluster["cpu_waste_pct"] < 90
    assert 0 < cluster["efficiency_score"] <= 100
    assert len(analysis["nodes"]) == 3
