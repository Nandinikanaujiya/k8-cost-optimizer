import json
import os

import pytest

import app as flask_app
from modules.analyzer import ResourceAnalyzer
from modules.cost_calculator import CostCalculator
from modules.k8s_client import KubernetesClient
from modules.prometheus_collector import PrometheusCollector
from modules.recommendation_engine import RecommendationEngine
from modules.report_generator import ReportGenerator


@pytest.fixture()
def client(monkeypatch):
    monkeypatch.setattr(flask_app, "DEMO_MODE", True)
    flask_app.app.config["TESTING"] = True
    with flask_app.app.test_client() as test_client:
        yield test_client


def test_health_and_dashboard_routes(client):
    res_health = client.get("/health")
    assert res_health.status_code == 200
    assert res_health.get_json()["status"] == "ok"

    res_home = client.get("/")
    assert res_home.status_code == 200
    assert b"K8s" in res_home.data


def test_api_analysis_and_simulate(client):
    res = client.get("/api/analysis?provider=AWS&window=7d&headroom=25&demo=true")
    assert res.status_code == 200
    data = res.get_json()
    assert data["metadata"]["provider"] == "AWS"
    assert data["metadata"]["window"] == "7d"
    assert data["metadata"]["headroom_pct"] == 25
    assert "efficiency_score" in data["cluster"]
    assert len(data["recommendations"]) > 0

    sim = client.post("/api/simulate", json={"provider": "Azure", "headroom": 20, "namespace": "production", "demo": True})
    assert sim.status_code == 200
    sim_data = sim.get_json()
    assert sim_data["provider"] == "Azure"
    assert all(r["namespace"] == "production" for r in sim_data["recommendations"])


def test_patch_and_report_downloads(client):
    analysis_res = client.get("/api/analysis?demo=true").get_json()
    first_rec = analysis_res["recommendations"][0]
    ns = first_rec["namespace"]
    target = first_rec["target"]

    patch_res = client.get(f"/api/patch/{ns}/{target}?demo=true")
    assert patch_res.status_code == 200
    assert b"apiVersion:" in patch_res.data

    for fmt in ("csv", "json", "html"):
        dl = client.get(f"/api/download/{fmt}?provider=GCP&demo=true")
        assert dl.status_code == 200
        assert len(dl.data) > 100


def test_report_generator_outputs(tmp_path):
    k8s = KubernetesClient(demo_mode=True)
    prom = PrometheusCollector(demo_mode=True)
    analysis = ResourceAnalyzer(k8s, prom).analyze()
    recs = RecommendationEngine(analysis, provider="GCP").generate()
    cost = CostCalculator("GCP").calculate_from_recommendations(recs, cluster_summary=analysis["cluster"])

    rg = ReportGenerator(analysis, recs, cost, report_dir=str(tmp_path))
    csv_path = rg.generate_csv()
    json_path = rg.generate_json()
    html_path = rg.generate_html()

    assert os.path.isfile(csv_path)
    assert os.path.isfile(json_path)
    assert os.path.isfile(html_path)

    with open(json_path, encoding="utf-8") as f:
        parsed = json.load(f)
    assert "cluster_summary" in parsed
    assert "recommendations" in parsed
