#!/usr/bin/env python3
"""
Kubernetes Cost Optimization Tool - CLI Runner
Run analysis and generate reports without the web dashboard.
"""

import argparse
import json
import logging
import os
import sys

from modules.k8s_client import KubernetesClient
from modules.prometheus_collector import PrometheusCollector
from modules.analyzer import ResourceAnalyzer
from modules.recommendation_engine import RecommendationEngine
from modules.cost_calculator import CostCalculator
from modules.report_generator import ReportGenerator

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)


def main():
    parser = argparse.ArgumentParser(description="Kubernetes Cost Optimization Tool")
    parser.add_argument("--prometheus-url", default=os.getenv("PROMETHEUS_URL", "http://localhost:9090"))
    parser.add_argument("--kubeconfig", default=os.getenv("KUBECONFIG", None))
    parser.add_argument("--in-cluster", action="store_true", default=False)
    parser.add_argument("--provider", choices=["GCP", "AWS", "Azure"], default="GCP")
    parser.add_argument("--output", choices=["csv", "json", "html", "all", "console"], default="all")
    args = parser.parse_args()

    print("\n╔══════════════════════════════════════════╗")
    print("║   Kubernetes Cost Optimization Tool       ║")
    print("╚══════════════════════════════════════════╝\n")

    print("⏳ Connecting to Kubernetes...")
    k8s = KubernetesClient(kubeconfig_path=args.kubeconfig, in_cluster=args.in_cluster)
    mode = "live cluster" if k8s.connected else "mock/demo data"
    print(f"   ✓ K8s source: {mode}")

    print("⏳ Connecting to Prometheus...")
    prom = PrometheusCollector(prometheus_url=args.prometheus_url)
    pmode = f"Prometheus @ {args.prometheus_url}" if prom.available else "simulated metrics"
    print(f"   ✓ Metrics source: {pmode}")

    print("⏳ Analyzing cluster resources...")
    analyzer = ResourceAnalyzer(k8s, prom)
    analysis = analyzer.analyze()
    cs = analysis["cluster"]

    print(f"   ✓ Found {cs['total_pods']} pods across {len(analysis['namespaces'])} namespaces")
    print(f"   ✓ CPU waste: {cs['cpu_waste_pct']}%  |  Memory waste: {cs['mem_waste_pct']}%")

    print("⏳ Generating recommendations...")
    engine = RecommendationEngine(analysis, provider=args.provider)
    recommendations = engine.generate()
    high = sum(1 for r in recommendations if r["priority"] == "HIGH")
    print(f"   ✓ {len(recommendations)} recommendations ({high} HIGH priority)")

    print(f"⏳ Calculating cost savings ({args.provider} pricing)...")
    calc = CostCalculator(provider=args.provider)
    cost_summary = calc.calculate_from_recommendations(recommendations)
    print(f"   ✓ Estimated saving: ${cost_summary['total_monthly_saving_usd']:.2f}/month  "
          f"(${cost_summary['total_annual_saving_usd']:.2f}/year)")

    if args.output in ("console",):
        _print_console(analysis, recommendations, cost_summary)
        return

    rg = ReportGenerator(analysis, recommendations, cost_summary)
    if args.output in ("csv", "all"):
        path = rg.generate_csv()
        print(f"\n📄 CSV report: {path}")
    if args.output in ("json", "all"):
        path = rg.generate_json()
        print(f"📄 JSON report: {path}")
    if args.output in ("html", "all"):
        path = rg.generate_html()
        print(f"📄 HTML report: {path}")

    print("\n✅ Done.\n")


def _print_console(analysis, recommendations, cost_summary):
    cs = analysis["cluster"]
    print("\n━━━━━━━━━━━━━━━━━━━━━━ CLUSTER SUMMARY ━━━━━━━━━━━━━━━━━━━━━━")
    print(f"  Pods: {cs['total_pods']}  |  Running: {cs['running_pods']}  |  Nodes: {cs['total_nodes']}")
    print(f"  CPU  requested: {cs['total_cpu_requested']:.3f} cores  |  actual: {cs['total_cpu_actual']:.3f} cores  |  wasted: {cs['cpu_waste_pct']}%")
    print(f"  Mem  requested: {cs['total_mem_requested']/1024**2:.0f} MiB  |  actual: {cs['total_mem_actual']/1024**2:.0f} MiB  |  wasted: {cs['mem_waste_pct']}%")

    print("\n━━━━━━━━━━━━━━━━━━━━━ TOP RECOMMENDATIONS ━━━━━━━━━━━━━━━━━━━━")
    for r in recommendations[:10]:
        print(f"  [{r['priority']:6s}] {r['type']:35s}  {r['namespace']:15s}/{r['target']}  → ${r['estimated_monthly_saving_usd']:.2f}/mo")

    print("\n━━━━━━━━━━━━━━━━━━━━━━ COST SAVINGS ━━━━━━━━━━━━━━━━━━━━━━━━━")
    print(f"  Monthly:  ${cost_summary['total_monthly_saving_usd']:.2f}")
    print(f"  Annual:   ${cost_summary['total_annual_saving_usd']:.2f}")
    for provider, saving in cost_summary["by_provider"].items():
        print(f"  {provider:8s}: ${saving:.2f}/month")
    print()


if __name__ == "__main__":
    main()
