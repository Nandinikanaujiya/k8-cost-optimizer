"""
Report Generator
Produces CSV, JSON, and self-contained HTML FinOps reports.
"""

import csv
import datetime
import html as html_lib
import json
import os
from typing import Any, Dict, List, Optional

DEFAULT_REPORT_DIR = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "reports",
)


def _ts() -> str:
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%d_%H%M%S")


def fmt_mem_mb(bytes_val: float) -> str:
    return f"{bytes_val / 1024**2:.1f} MiB"


def fmt_cpu(cores: float) -> str:
    if cores <= 0:
        return "0m"
    return f"{cores * 1000:.0f}m" if cores < 1 else f"{cores:.2f}"


class ReportGenerator:
    """Exports cluster analysis, recommendations, and cost savings to CSV, JSON, and HTML."""

    def __init__(
        self,
        analysis: Dict[str, Any],
        recommendations: List[Dict[str, Any]],
        cost_summary: Dict[str, Any],
        report_dir: Optional[str] = None,
    ):
        self.analysis = analysis
        self.recommendations = recommendations
        self.cost_summary = cost_summary
        self.report_dir = os.path.abspath(report_dir or DEFAULT_REPORT_DIR)
        os.makedirs(self.report_dir, exist_ok=True)

    # ── CSV ──────────────────────────────────────────────────────────────────

    def generate_csv(self) -> str:
        path = os.path.join(self.report_dir, f"k8s_cost_report_{_ts()}.csv")
        with open(path, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(["=== POD RESOURCE UTILIZATION ==="])
            w.writerow([
                "Namespace", "Pod", "Status", "QoS",
                "CPU Request", "CPU Actual", "CPU P95", "CPU Util%", "CPU Wasted",
                "Mem Request (MiB)", "Mem Actual (MiB)", "Mem P95 (MiB)", "Mem Util%", "Mem Wasted (MiB)",
                "Issues",
            ])
            for p in self.analysis.get("pods", []):
                w.writerow([
                    p["namespace"], p["name"], p["status"], p.get("qos_class", ""),
                    fmt_cpu(p["cpu_request"]), fmt_cpu(p["cpu_actual"]), fmt_cpu(p.get("cpu_p95", p["cpu_actual"])),
                    f'{p["cpu_util_pct"]}%', fmt_cpu(p["cpu_wasted"]),
                    f'{p["memory_request"] / 1024**2:.1f}',
                    f'{p["memory_actual"] / 1024**2:.1f}',
                    f'{p.get("memory_p95", p["memory_actual"]) / 1024**2:.1f}',
                    f'{p["memory_util_pct"]}%',
                    f'{p["memory_wasted"] / 1024**2:.1f}',
                    "|".join(p.get("issues", [])),
                ])
            w.writerow([])

            w.writerow(["=== RECOMMENDATIONS ==="])
            w.writerow([
                "Priority", "Type", "Namespace", "Target",
                "Description", "Action",
                "Current CPU Req", "Recommended CPU Req",
                "Current Mem Req", "Recommended Mem Req",
                "Est. Monthly Saving (USD)",
            ])
            for r in self.recommendations:
                w.writerow([
                    r.get("priority"), r.get("type"), r.get("namespace"), r.get("target"),
                    r.get("description", ""), r.get("action", ""),
                    r.get("current_cpu_request", ""), r.get("recommended_cpu_request", ""),
                    r.get("current_mem_request", ""), r.get("recommended_mem_request", ""),
                    f'${r.get("estimated_monthly_saving_usd", 0):.2f}',
                ])
            w.writerow([])

            w.writerow(["=== COST SUMMARY ==="])
            cs = self.cost_summary
            w.writerow(["Cloud Provider", cs.get("pricing_assumptions", {}).get("provider", "GCP")])
            w.writerow(["Current Monthly Cost (USD)", f'${cs.get("current_monthly_cost_usd", 0):.2f}'])
            w.writerow(["Optimized Monthly Cost (USD)", f'${cs.get("optimized_monthly_cost_usd", 0):.2f}'])
            w.writerow(["Total CPU Cores Saved", cs.get("total_cpu_cores_saved", 0)])
            w.writerow(["Total Memory Saved (GiB)", cs.get("total_memory_gib_saved", 0)])
            w.writerow(["Estimated Monthly Saving (USD)", f'${cs.get("total_monthly_saving_usd", 0):.2f}'])
            w.writerow(["Estimated Annual Saving (USD)", f'${cs.get("total_annual_saving_usd", 0):.2f}'])
        return path

    # ── JSON ─────────────────────────────────────────────────────────────────

    def generate_json(self) -> str:
        path = os.path.join(self.report_dir, f"k8s_cost_report_{_ts()}.json")
        payload = {
            "generated_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
            "metadata": self.analysis.get("metadata", {}),
            "cluster_summary": self.analysis.get("cluster", {}),
            "nodes": self.analysis.get("nodes", []),
            "namespaces": self.analysis.get("namespaces", []),
            "pods": self.analysis.get("pods", []),
            "deployments": self.analysis.get("deployments", []),
            "recommendations": self.recommendations,
            "cost_summary": self.cost_summary,
        }
        with open(path, "w", encoding="utf-8") as f:
            json.dump(payload, f, indent=2, default=str)
        return path

    # ── HTML ─────────────────────────────────────────────────────────────────

    def generate_html(self) -> str:
        path = os.path.join(self.report_dir, f"k8s_cost_report_{_ts()}.html")
        cs = self.analysis.get("cluster", {})
        cost = self.cost_summary
        pricing = cost.get("pricing_assumptions", {})
        esc = html_lib.escape

        pod_rows = ""
        for p in self.analysis.get("pods", []):
            issues = p.get("issues", [])
            badge_color = "green"
            if issues:
                if any(i in issues for i in ("idle_cpu", "idle_memory", "oom_risk", "throttling_risk")):
                    badge_color = "red"
                elif any(i in issues for i in ("overprovisioned_cpu", "overprovisioned_memory")):
                    badge_color = "orange"
                else:
                    badge_color = "blue"
            issues_html = " ".join(
                f'<span class="badge badge-{badge_color}">{esc(i)}</span>'
                for i in issues
            ) or '<span class="badge badge-green">OK</span>'
            pod_rows += f"""
            <tr>
                <td>{esc(str(p["namespace"]))}</td>
                <td>{esc(str(p["name"]))}</td>
                <td>{esc(str(p["status"]))}</td>
                <td>{esc(fmt_cpu(p["cpu_request"]))}</td>
                <td>{esc(fmt_cpu(p["cpu_actual"]))}</td>
                <td>{p["cpu_util_pct"]}%</td>
                <td>{esc(fmt_mem_mb(p["memory_request"]))}</td>
                <td>{esc(fmt_mem_mb(p["memory_actual"]))}</td>
                <td>{p["memory_util_pct"]}%</td>
                <td>{issues_html}</td>
            </tr>"""

        rec_rows = ""
        for r in self.recommendations:
            pclass = {"HIGH": "priority-high", "MEDIUM": "priority-med", "LOW": "priority-low"}.get(
                r.get("priority", ""), ""
            )
            rec_rows += f"""
            <tr>
                <td><span class="{pclass}">{esc(str(r.get("priority", "")))}</span></td>
                <td>{esc(str(r.get("type", "")))}</td>
                <td>{esc(str(r.get("namespace", "")))}</td>
                <td>{esc(str(r.get("target", "")))}</td>
                <td class="desc-cell">{esc(str(r.get("description", "")))}</td>
                <td>{esc(str(r.get("current_cpu_request", "")))}</td>
                <td>{esc(str(r.get("recommended_cpu_request", "")))}</td>
                <td class="saving-highlight">${r.get("estimated_monthly_saving_usd", 0):.2f}</td>
            </tr>"""

        ns_rows = ""
        for ns in self.analysis.get("namespaces", []):
            ns_rows += f"""
            <tr>
                <td>{esc(str(ns["name"]))}</td>
                <td>{ns.get("pod_count", 0)}</td>
                <td>{esc(fmt_cpu(ns.get("cpu_requested", 0)))}</td>
                <td>{esc(fmt_cpu(ns["cpu_used"]))}</td>
                <td>{esc(fmt_mem_mb(ns.get("memory_requested", 0)))}</td>
                <td>{esc(fmt_mem_mb(ns["memory_used"]))}</td>
            </tr>"""

        now_str = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
        provider_label = esc(str(pricing.get("provider", "GCP")))
        instance_label = esc(str(pricing.get("reference_instance", "")))

        html_doc = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Kubernetes Cost Optimization Report</title>
<style>
  :root {{
    --bg: #0a0e1a; --surface: #111827; --surface2: #1a2235;
    --border: #1f2d45; --text: #e2e8f0; --text-dim: #94a3b8;
    --accent: #38bdf8; --green: #22c55e; --red: #ef4444;
    --orange: #f97316;
  }}
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  body {{ background: var(--bg); color: var(--text); font-family: system-ui, -apple-system, sans-serif; padding: 2rem; }}
  h1 {{ font-size: 1.9rem; font-weight: 700; color: var(--accent); margin-bottom: 0.25rem; }}
  .subtitle {{ color: var(--text-dim); font-size: 0.9rem; margin-bottom: 2rem; }}
  .grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(170px, 1fr)); gap: 1rem; margin-bottom: 2rem; }}
  .card {{ background: var(--surface); border: 1px solid var(--border); border-radius: 10px; padding: 1.15rem; }}
  .card .label {{ color: var(--text-dim); font-size: 0.75rem; text-transform: uppercase; letter-spacing: 0.05em; margin-bottom: 0.45rem; }}
  .card .value {{ font-size: 1.65rem; font-weight: 700; font-family: ui-monospace, SFMono-Regular, monospace; }}
  .green {{ color: var(--green); }} .red {{ color: var(--red); }} .blue {{ color: var(--accent); }} .orange {{ color: var(--orange); }}
  h2 {{ font-size: 1.05rem; font-weight: 600; color: var(--accent); margin: 2rem 0 1rem; border-bottom: 1px solid var(--border); padding-bottom: 0.5rem; }}
  table {{ width: 100%; border-collapse: collapse; font-size: 0.82rem; }}
  th {{ background: var(--surface2); color: var(--text-dim); text-align: left; padding: 0.6rem 0.75rem; font-weight: 600; text-transform: uppercase; font-size: 0.7rem; }}
  td {{ padding: 0.55rem 0.75rem; border-bottom: 1px solid var(--border); vertical-align: top; }}
  .badge {{ display: inline-block; padding: 0.15rem 0.5rem; border-radius: 9999px; font-size: 0.7rem; font-weight: 600; margin: 0.1rem; }}
  .badge-green {{ background: #052e16; color: #86efac; }}
  .badge-red {{ background: #2d0a0a; color: #fca5a5; }}
  .badge-orange {{ background: #2d1600; color: #fdba74; }}
  .badge-blue {{ background: #0c2340; color: #7dd3fc; }}
  .priority-high {{ color: var(--red); font-weight: 700; }}
  .priority-med {{ color: var(--orange); font-weight: 600; }}
  .priority-low {{ color: var(--accent); }}
  .desc-cell {{ max-width: 320px; color: var(--text-dim); font-size: 0.78rem; }}
  .table-wrap {{ overflow-x: auto; background: var(--surface); border: 1px solid var(--border); border-radius: 10px; }}
  .saving-highlight {{ font-family: ui-monospace, monospace; font-weight: 700; color: var(--green); }}
  footer {{ margin-top: 3rem; color: var(--text-dim); font-size: 0.75rem; text-align: center; }}
</style>
</head>
<body>
<h1>Kubernetes Cost Optimization Report</h1>
<div class="subtitle">Generated: {esc(now_str)} &nbsp;|&nbsp; Pricing: {provider_label} {instance_label}</div>

<h2>Cluster FinOps Overview</h2>
<div class="grid">
  <div class="card"><div class="label">Efficiency Score</div><div class="value blue">{cs.get("efficiency_score", 0)} ({esc(str(cs.get("efficiency_grade", "C")))})</div></div>
  <div class="card"><div class="label">Total Pods</div><div class="value blue">{cs.get("total_pods", 0)}</div></div>
  <div class="card"><div class="label">Idle / Over-Prov</div><div class="value red">{cs.get("idle_count", 0)} / {cs.get("overprovisioned_count", 0)}</div></div>
  <div class="card"><div class="label">CPU Waste %</div><div class="value red">{cs.get("cpu_waste_pct", 0)}%</div></div>
  <div class="card"><div class="label">Mem Waste %</div><div class="value orange">{cs.get("mem_waste_pct", 0)}%</div></div>
  <div class="card"><div class="label">Current Spend/mo</div><div class="value orange">${cost.get("current_monthly_cost_usd", 0):.2f}</div></div>
  <div class="card"><div class="label">Monthly Saving</div><div class="value green">${cost.get("total_monthly_saving_usd", 0):.2f}</div></div>
  <div class="card"><div class="label">Annual Saving</div><div class="value green">${cost.get("total_annual_saving_usd", 0):.2f}</div></div>
</div>

<h2>Prioritized Recommendations</h2>
<div class="table-wrap">
<table>
<thead><tr><th>Priority</th><th>Type</th><th>Namespace</th><th>Target</th><th>Description</th><th>Current CPU</th><th>Recommended CPU</th><th>Monthly Saving</th></tr></thead>
<tbody>{rec_rows}</tbody>
</table>
</div>

<h2>Pod Resource Utilization</h2>
<div class="table-wrap">
<table>
<thead><tr><th>Namespace</th><th>Pod</th><th>Status</th><th>CPU Req</th><th>CPU Actual</th><th>CPU Util</th><th>Mem Req</th><th>Mem Actual</th><th>Mem Util</th><th>Issues</th></tr></thead>
<tbody>{pod_rows}</tbody>
</table>
</div>

<h2>Namespace Resource Usage</h2>
<div class="table-wrap">
<table>
<thead><tr><th>Namespace</th><th>Pods</th><th>CPU Req</th><th>CPU Actual</th><th>Mem Req</th><th>Mem Actual</th></tr></thead>
<tbody>{ns_rows}</tbody>
</table>
</div>

<footer>Kubernetes Cost Optimizer &nbsp;|&nbsp; {provider_label}: ${pricing.get("cpu_per_core_hour_usd", 0):.5f}/vCPU-hr, ${pricing.get("mem_per_gib_hour_usd", 0):.5f}/GiB-hr</footer>
</body>
</html>"""

        with open(path, "w", encoding="utf-8") as f:
            f.write(html_doc)
        return path
