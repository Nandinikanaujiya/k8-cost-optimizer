#!/usr/bin/env python3
"""
Kubernetes Cost Optimization Tool - CLI Runner
Run cluster analysis, print FinOps summary, and export CSV/JSON/HTML reports.
"""

import argparse
import logging
import os
import sys

from modules.analyzer import ResourceAnalyzer
from modules.cost_calculator import CostCalculator
from modules.k8s_client import KubernetesClient
from modules.prometheus_collector import PrometheusCollector
from modules.recommendation_engine import RecommendationEngine
from modules.report_generator import ReportGenerator

logging.basicConfig(level=logging.WARNING, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)


def _configure_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass


def main() -> int:
    _configure_stdio()

    parser = argparse.ArgumentParser(description="Kubernetes Cost Optimization & FinOps CLI")
    parser.add_argument("--prometheus-url", default=os.getenv("PROMETHEUS_URL", "http://localhost:9090"))
    parser.add_argument("--kubeconfig", default=os.getenv("KUBECONFIG", None))
    parser.add_argument("--in-cluster", action="store_true", default=False)
    parser.add_argument("--demo", action="store_true", default=False, help="Skip live cluster/Prometheus checks")
    parser.add_argument("--provider", choices=["GCP", "AWS", "Azure"], default="GCP")
    parser.add_argument("--window", choices=["1h", "6h", "24h", "7d"], default="24h")
    parser.add_argument("--headroom", type=float, default=30.0, help="Right-sizing headroom % above P95 (10-100)")
    parser.add_argument("--output", choices=["csv", "json", "html", "all", "console"], default="all")
    args = parser.parse_args()

    headroom_ratio = max(0.10, min(args.headroom / 100.0, 1.00))

    print("\n+----------------------------------------------+")
    print("|    Kubernetes Cost Optimizer & FinOps CLI    |")
    print("+----------------------------------------------+\n")

    k8s = KubernetesClient(kubeconfig_path=args.kubeconfig, in_cluster=args.in_cluster, demo_mode=args.demo)
    prom = PrometheusCollector(prometheus_url=args.prometheus_url, window=args.window, demo_mode=args.demo)

    print(f"  K8s source        : {'live cluster' if k8s.connected else 'demo/mock cluster'}")
    print(f"  Prometheus source : {args.prometheus_url if prom.available else 'simulated metrics'} (window={args.window})")

    analyzer = ResourceAnalyzer(k8s, prom)
    analysis = analyzer.analyze()
    cs = analysis["cluster"]

    engine = RecommendationEngine(analysis, provider=args.provider, headroom_pct=headroom_ratio)
    recommendations = engine.generate()

    calc = CostCalculator(provider=args.provider)
    cost_summary = calc.calculate_from_recommendations(recommendations, cluster_summary=cs)

    print(f"  Analyzed          : {cs['total_pods']} pods, {cs['total_nodes']} nodes, {len(analysis['namespaces'])} namespaces")
    print(f"  FinOps Score      : {cs['efficiency_score']}/100 (Grade {cs['efficiency_grade']})")
    print(f"  Resource Waste    : CPU {cs['cpu_waste_pct']}%  |  Memory {cs['mem_waste_pct']}%")
    print(f"  Recommendations   : {len(recommendations)} total ({sum(1 for r in recommendations if r['priority'] == 'HIGH')} HIGH)")
    print(
        f"  Potential Savings : ${cost_summary['total_monthly_saving_usd']:.2f}/month "
        f"(${cost_summary['total_annual_saving_usd']:.2f}/year, {cost_summary['savings_pct']}% spend reduction)\n"
    )

    if args.output == "console":
        _print_console(analysis, recommendations, cost_summary)
        return 0

    rg = ReportGenerator(analysis, recommendations, cost_summary)
    if args.output in ("csv", "all"):
        print(f"  CSV report  : {rg.generate_csv()}")
    if args.output in ("json", "all"):
        print(f"  JSON report : {rg.generate_json()}")
    if args.output in ("html", "all"):
        print(f"  HTML report : {rg.generate_html()}")
    print("\nDone.\n")
    return 0


def _print_console(analysis, recommendations, cost_summary) -> None:
    cs = analysis["cluster"]
    print("==================== CLUSTER SUMMARY ====================")
    print(f"  Pods     : {cs['total_pods']} total ({cs['running_pods']} running, {cs['pending_pods']} pending)")
    print(f"  CPU      : {cs['total_cpu_requested']:.3f} req | {cs['total_cpu_actual']:.3f} actual | {cs['cpu_waste_pct']}% wasted")
    print(f"  Memory   : {cs['total_mem_requested'] / 1024**2:.0f} MiB req | {cs['total_mem_actual'] / 1024**2:.0f} MiB actual | {cs['mem_waste_pct']}% wasted")

    print("\n================== TOP RECOMMENDATIONS ==================")
    for r in recommendations[:10]:
        print(
            f"  [{r['priority']:6s}] {r['type']:33s} "
            f"{r['namespace']:12s}/{r['target']:30s} -> ${r['estimated_monthly_saving_usd']:.2f}/mo"
        )

    print("\n===================== COST SUMMARY ======================")
    print(f"  Current Spend   : ${cost_summary['current_monthly_cost_usd']:.2f}/month")
    print(f"  Optimized Spend : ${cost_summary['optimized_monthly_cost_usd']:.2f}/month")
    print(f"  Monthly Saving  : ${cost_summary['total_monthly_saving_usd']:.2f}/month ({cost_summary['savings_pct']}%)")
    print(f"  Annual Saving   : ${cost_summary['total_annual_saving_usd']:.2f}/year")
    for provider, saving in cost_summary["by_provider"].items():
        print(f"    - {provider:6s}: ${saving:.2f}/month")
    print()


if __name__ == "__main__":
    raise SystemExit(main())
