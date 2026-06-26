"""
Kubernetes Cost Optimization Tool - Flask Dashboard
Main application entry point.
"""

import json
import os
import logging
from flask import Flask, render_template, jsonify, send_file

from modules.k8s_client import KubernetesClient
from modules.prometheus_collector import PrometheusCollector
from modules.analyzer import ResourceAnalyzer
from modules.recommendation_engine import RecommendationEngine
from modules.cost_calculator import CostCalculator
from modules.report_generator import ReportGenerator

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

app = Flask(__name__)

PROMETHEUS_URL = os.getenv("PROMETHEUS_URL", "http://localhost:9090")
KUBECONFIG     = os.getenv("KUBECONFIG", None)
IN_CLUSTER     = os.getenv("IN_CLUSTER", "false").lower() == "true"
CLOUD_PROVIDER = os.getenv("CLOUD_PROVIDER", "GCP")


def run_analysis():
    k8s  = KubernetesClient(kubeconfig_path=KUBECONFIG, in_cluster=IN_CLUSTER)
    prom = PrometheusCollector(prometheus_url=PROMETHEUS_URL)
    analyzer = ResourceAnalyzer(k8s, prom)
    analysis = analyzer.analyze()

    engine = RecommendationEngine(analysis, provider=CLOUD_PROVIDER)
    recommendations = engine.generate()

    calc = CostCalculator(provider=CLOUD_PROVIDER)
    cost_summary = calc.calculate_from_recommendations(recommendations)

    return analysis, recommendations, cost_summary


@app.route("/")
def dashboard():
    return render_template("dashboard.html")


@app.route("/api/analysis")
def api_analysis():
    analysis, recommendations, cost_summary = run_analysis()
    return jsonify({
        "cluster": analysis["cluster"],
        "namespaces": analysis["namespaces"],
        "pods": analysis["pods"],
        "deployments": analysis["deployments"],
        "recommendations": recommendations,
        "cost_summary": cost_summary,
    })


@app.route("/api/download/csv")
def download_csv():
    analysis, recommendations, cost_summary = run_analysis()
    rg = ReportGenerator(analysis, recommendations, cost_summary)
    path = rg.generate_csv()
    return send_file(path, as_attachment=True)


@app.route("/api/download/json")
def download_json():
    analysis, recommendations, cost_summary = run_analysis()
    rg = ReportGenerator(analysis, recommendations, cost_summary)
    path = rg.generate_json()
    return send_file(path, as_attachment=True)


@app.route("/api/download/html")
def download_html():
    analysis, recommendations, cost_summary = run_analysis()
    rg = ReportGenerator(analysis, recommendations, cost_summary)
    path = rg.generate_html()
    return send_file(path, as_attachment=True)


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=True)
