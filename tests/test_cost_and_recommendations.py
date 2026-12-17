import pytest

from modules.analyzer import ResourceAnalyzer
from modules.cost_calculator import PROVIDERS, CostCalculator
from modules.k8s_client import KubernetesClient
from modules.prometheus_collector import PrometheusCollector
from modules.recommendation_engine import RecommendationEngine


@pytest.mark.parametrize("provider", list(PROVIDERS.keys()))
def test_cost_summary_matches_provider_totals_without_double_counting(provider):
    k8s = KubernetesClient(demo_mode=True)
    prom = PrometheusCollector(demo_mode=True)
    analysis = ResourceAnalyzer(k8s, prom).analyze()

    recs = RecommendationEngine(analysis, provider=provider, headroom_pct=0.30).generate()
    summary = CostCalculator(provider=provider).calculate_from_recommendations(
        recs, cluster_summary=analysis["cluster"]
    )

    # Exact consistency between headline monthly saving and selected provider breakdown
    assert summary["total_monthly_saving_usd"] == pytest.approx(summary["by_provider"][provider], abs=0.02)
    assert summary["total_annual_saving_usd"] == pytest.approx(summary["total_monthly_saving_usd"] * 12, abs=0.02)
    assert summary["current_monthly_cost_usd"] > summary["optimized_monthly_cost_usd"]

    # Advisory namespace recs do not double-count pod savings
    ns_recs = [r for r in recs if r["type"] == "REVIEW_IDLE_NAMESPACE"]
    assert all(r["estimated_monthly_saving_usd"] == 0.0 for r in ns_recs)

    # Pods belonging to broken deployments are not double-counted
    pod_targets = [r["target"] for r in recs if r["type"] == "REMOVE_IDLE_POD"]
    assert "notification-svc-8b7d6e-z3r7v" not in pod_targets
    assert "test-runner-9f2a1d-v4c6m" not in pod_targets


def test_recommendations_include_yaml_patches_and_respond_to_headroom():
    k8s = KubernetesClient(demo_mode=True)
    prom = PrometheusCollector(demo_mode=True)
    analysis = ResourceAnalyzer(k8s, prom).analyze()

    recs_low = RecommendationEngine(analysis, provider="GCP", headroom_pct=0.15).generate()
    recs_high = RecommendationEngine(analysis, provider="GCP", headroom_pct=0.50).generate()

    assert all("yaml_patch" in r and "apiVersion:" in r["yaml_patch"] for r in recs_low)

    saving_low = CostCalculator("GCP").calculate_from_recommendations(recs_low)["total_monthly_saving_usd"]
    saving_high = CostCalculator("GCP").calculate_from_recommendations(recs_high)["total_monthly_saving_usd"]
    assert saving_low > saving_high
