#!/usr/bin/env python3
"""
Static GitHub Pages Builder
Generates a self-contained static FinOps dashboard site from the live Python
analysis engine so every provider, lookback window, headroom slider value,
and report download works interactively on GitHub Pages.
"""

import argparse
import json
import os
import sys

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

from modules.analyzer import ResourceAnalyzer
from modules.cost_calculator import PROVIDERS, CostCalculator
from modules.k8s_client import KubernetesClient
from modules.prometheus_collector import VALID_WINDOWS, PrometheusCollector
from modules.recommendation_engine import RecommendationEngine
from modules.report_generator import ReportGenerator

HEADROOM_STEPS = [15, 20, 25, 30, 35, 40, 45, 50]


def build_site(output_dir: str) -> None:
    out = os.path.abspath(output_dir)
    data_dir = os.path.join(out, "data")
    reports_dir = os.path.join(out, "reports")
    os.makedirs(data_dir, exist_ok=True)
    os.makedirs(reports_dir, exist_ok=True)

    # 1. Render static index.html with Pages mode flag injected
    template_path = os.path.join(ROOT_DIR, "templates", "dashboard.html")
    with open(template_path, encoding="utf-8") as f:
        html_src = f.read()

    pages_flag = "<script>window.__PAGES_MODE__ = true;</script>\n</head>"
    if "</head>" not in html_src:
        raise RuntimeError("Invalid dashboard.html template: missing </head>")
    static_html = html_src.replace("</head>", pages_flag, 1)

    with open(os.path.join(out, "index.html"), "w", encoding="utf-8") as f:
        f.write(static_html)

    # Prevent GitHub Pages Jekyll processing
    with open(os.path.join(out, ".nojekyll"), "w", encoding="utf-8") as f:
        f.write("")

    k8s = KubernetesClient(demo_mode=True)

    # 2. Precompute analysis JSONs for all (provider, window, headroom) combinations
    for window in sorted(VALID_WINDOWS):
        prom = PrometheusCollector(window=window, demo_mode=True)
        analysis = ResourceAnalyzer(k8s, prom).analyze()

        for provider in PROVIDERS:
            calc = CostCalculator(provider=provider)
            for headroom in HEADROOM_STEPS:
                recs = RecommendationEngine(
                    analysis,
                    provider=provider,
                    headroom_pct=headroom / 100.0,
                ).generate()
                cost_summary = calc.calculate_from_recommendations(
                    recs,
                    cluster_summary=analysis["cluster"],
                )
                payload = {
                    "cluster": analysis["cluster"],
                    "metadata": {
                        **analysis.get("metadata", {}),
                        "provider": provider,
                        "headroom_pct": headroom,
                    },
                    "nodes": analysis["nodes"],
                    "namespaces": analysis["namespaces"],
                    "pods": analysis["pods"],
                    "deployments": analysis["deployments"],
                    "recommendations": recs,
                    "cost_summary": cost_summary,
                }
                fname = f"{provider}_{window}_{headroom}.json"
                with open(os.path.join(data_dir, fname), "w", encoding="utf-8") as f:
                    json.dump(payload, f, separators=(",", ":"), default=str)

    # 3. Precompute static CSV/JSON/HTML reports for default 24h window per provider
    prom_default = PrometheusCollector(window="24h", demo_mode=True)
    analysis_default = ResourceAnalyzer(k8s, prom_default).analyze()
    for provider in PROVIDERS:
        recs = RecommendationEngine(analysis_default, provider=provider, headroom_pct=0.30).generate()
        cost = CostCalculator(provider=provider).calculate_from_recommendations(
            recs,
            cluster_summary=analysis_default["cluster"],
        )
        rg = ReportGenerator(analysis_default, recs, cost, report_dir=reports_dir)
        for ext, gen_fn in (("csv", rg.generate_csv), ("json", rg.generate_json), ("html", rg.generate_html)):
            generated = gen_fn()
            target = os.path.join(reports_dir, f"k8s_cost_report_{provider}.{ext}")
            if os.path.exists(target):
                os.remove(target)
            os.replace(generated, target)


def main() -> int:
    parser = argparse.ArgumentParser(description="Build static GitHub Pages bundle")
    parser.add_argument("--out", default="_site", help="Output directory for static site")
    args = parser.parse_args()
    build_site(args.out)
    print(f"Static GitHub Pages bundle built at: {os.path.abspath(args.out)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
