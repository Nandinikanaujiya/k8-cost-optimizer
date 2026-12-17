"""
Kubernetes Cost Optimization Tool - Flask Web Dashboard & API
Main application entry point.
"""

import logging
import os
from typing import Any, Dict, Tuple

from flask import Flask, Response, jsonify, render_template, request, send_file

from modules.analyzer import ResourceAnalyzer
from modules.cost_calculator import PROVIDERS, CostCalculator
from modules.k8s_client import KubernetesClient
from modules.prometheus_collector import VALID_WINDOWS, PrometheusCollector
from modules.recommendation_engine import RecommendationEngine
from modules.report_generator import ReportGenerator

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

app = Flask(__name__)

PROMETHEUS_URL = os.getenv("PROMETHEUS_URL", "http://localhost:9090")
KUBECONFIG = os.getenv("KUBECONFIG", None)
IN_CLUSTER = os.getenv("IN_CLUSTER", "false").lower() == "true"
CLOUD_PROVIDER = os.getenv("CLOUD_PROVIDER", "GCP")
DEMO_MODE = os.getenv("DEMO_MODE", "false").lower() == "true"


def _parse_params(source: Dict[str, Any]) -> Tuple[str, str, float, bool]:
    provider = source.get("provider", CLOUD_PROVIDER)
    if provider not in PROVIDERS:
        provider = "GCP"

    window = source.get("window", "24h")
    if window not in VALID_WINDOWS:
        window = "24h"

    try:
        headroom_pct = float(source.get("headroom", 30)) / 100.0
    except (TypeError, ValueError):
        headroom_pct = 0.30
    headroom_pct = max(0.10, min(headroom_pct, 1.00))

    demo_raw = str(source.get("demo", "auto")).lower()
    demo_mode = DEMO_MODE or demo_raw == "true"
    return provider, window, headroom_pct, demo_mode


def run_analysis(
    provider: str = CLOUD_PROVIDER,
    window: str = "24h",
    headroom_pct: float = 0.30,
    demo_mode: bool = DEMO_MODE,
) -> Tuple[Dict[str, Any], list, Dict[str, Any]]:
    k8s = KubernetesClient(kubeconfig_path=KUBECONFIG, in_cluster=IN_CLUSTER, demo_mode=demo_mode)
    prom = PrometheusCollector(prometheus_url=PROMETHEUS_URL, window=window, demo_mode=demo_mode)
    analyzer = ResourceAnalyzer(k8s, prom)
    analysis = analyzer.analyze()

    engine = RecommendationEngine(analysis, provider=provider, headroom_pct=headroom_pct)
    recommendations = engine.generate()

    calc = CostCalculator(provider=provider)
    cost_summary = calc.calculate_from_recommendations(
        recommendations,
        cluster_summary=analysis["cluster"],
    )
    return analysis, recommendations, cost_summary


@app.route("/")
def dashboard():
    return render_template("dashboard.html")


@app.route("/health")
def health():
    return jsonify({"status": "ok", "service": "k8s-cost-optimizer"}), 200


@app.route("/api/analysis")
def api_analysis():
    provider, window, headroom_pct, demo_mode = _parse_params(request.args)
    analysis, recommendations, cost_summary = run_analysis(
        provider=provider,
        window=window,
        headroom_pct=headroom_pct,
        demo_mode=demo_mode,
    )
    return jsonify({
        "cluster": analysis["cluster"],
        "metadata": {
            **analysis.get("metadata", {}),
            "provider": provider,
            "headroom_pct": round(headroom_pct * 100),
        },
        "nodes": analysis["nodes"],
        "namespaces": analysis["namespaces"],
        "pods": analysis["pods"],
        "deployments": analysis["deployments"],
        "recommendations": recommendations,
        "cost_summary": cost_summary,
    })


@app.route("/api/simulate", methods=["POST"])
def api_simulate():
    payload = request.get_json(silent=True) or {}
    provider, window, headroom_pct, demo_mode = _parse_params(payload)
    target_ns = payload.get("namespace", "ALL")

    analysis, recommendations, _ = run_analysis(
        provider=provider,
        window=window,
        headroom_pct=headroom_pct,
        demo_mode=demo_mode,
    )
    if target_ns and target_ns != "ALL":
        recommendations = [r for r in recommendations if r.get("namespace") == target_ns]

    calc = CostCalculator(provider=provider)
    cost_summary = calc.calculate_from_recommendations(
        recommendations,
        cluster_summary=analysis["cluster"],
    )
    return jsonify({
        "provider": provider,
        "window": window,
        "headroom_pct": round(headroom_pct * 100),
        "namespace": target_ns,
        "recommendation_count": len(recommendations),
        "cost_summary": cost_summary,
        "recommendations": recommendations,
    })


@app.route("/api/patch/<namespace>/<pod>")
def api_patch(namespace: str, pod: str):
    provider, window, headroom_pct, demo_mode = _parse_params(request.args)
    _, recommendations, _ = run_analysis(
        provider=provider,
        window=window,
        headroom_pct=headroom_pct,
        demo_mode=demo_mode,
    )
    for rec in recommendations:
        if rec.get("namespace") == namespace and rec.get("target") == pod:
            yaml_patch = rec.get("yaml_patch", "")
            return Response(
                yaml_patch,
                mimetype="application/yaml",
                headers={"Content-Disposition": f'attachment; filename="{pod}-patch.yaml"'},
            )
    return jsonify({"error": f"No recommendation patch found for {namespace}/{pod}"}), 404


def _build_report_response(fmt: str):
    provider, window, headroom_pct, demo_mode = _parse_params(request.args)
    analysis, recommendations, cost_summary = run_analysis(
        provider=provider,
        window=window,
        headroom_pct=headroom_pct,
        demo_mode=demo_mode,
    )
    rg = ReportGenerator(analysis, recommendations, cost_summary)
    generators = {
        "csv": rg.generate_csv,
        "json": rg.generate_json,
        "html": rg.generate_html,
    }
    path = generators[fmt]()
    return send_file(path, as_attachment=True)


@app.route("/api/download/csv")
def download_csv():
    return _build_report_response("csv")


@app.route("/api/download/json")
def download_json():
    return _build_report_response("json")


@app.route("/api/download/html")
def download_html():
    return _build_report_response("html")


if __name__ == "__main__":
    port = int(os.getenv("PORT", "5000"))
    debug = os.getenv("FLASK_DEBUG", "false").lower() == "true"
    app.run(host="0.0.0.0", port=port, debug=debug)
