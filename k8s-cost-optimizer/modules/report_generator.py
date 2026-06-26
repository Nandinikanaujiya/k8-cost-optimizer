"""
Report Generator
Produces CSV, JSON, and HTML reports from analysis and recommendations.
"""

import csv
import json
import os
import datetime
from typing import Dict, List, Any

import html


 #from streamlit import html

REPORT_DIR = "reports"


def _ensure_dir():
    os.makedirs(REPORT_DIR, exist_ok=True)


def _ts() -> str:
    return datetime.datetime.now().strftime("%Y%m%d_%H%M%S")


def fmt_mem_mb(b: float) -> str:
    return f"{b / 1024**2:.1f} MiB"


def fmt_cpu(c: float) -> str:
    return f"{c * 1000:.0f}m" if c < 1 else f"{c:.2f}"


class ReportGenerator:
    def __init__(self, analysis: Dict, recommendations: List[Dict], cost_summary: Dict):
        self.analysis = analysis
        self.recommendations = recommendations
        self.cost_summary = cost_summary
        _ensure_dir()

    # ── CSV ──────────────────────────────────────────────────────────────────

    def generate_csv(self) -> str:
        path = os.path.join(REPORT_DIR, f"k8s_cost_report_{_ts()}.csv")
        with open(path, "w", newline="") as f:
            w = csv.writer(f)
            # Pod resource utilization
            w.writerow(["=== POD RESOURCE UTILIZATION ==="])
            w.writerow(["Namespace", "Pod", "Status",
                        "CPU Request", "CPU Actual", "CPU Util%", "CPU Wasted",
                        "Mem Request (MiB)", "Mem Actual (MiB)", "Mem Util%", "Mem Wasted (MiB)",
                        "Issues"])
            for p in self.analysis.get("pods", []):
                w.writerow([
                    p["namespace"], p["name"], p["status"],
                    fmt_cpu(p["cpu_request"]), fmt_cpu(p["cpu_actual"]),
                    f'{p["cpu_util_pct"]}%', fmt_cpu(p["cpu_wasted"]),
                    f'{p["memory_request"]/1024**2:.1f}',
                    f'{p["memory_actual"]/1024**2:.1f}',
                    f'{p["memory_util_pct"]}%',
                    f'{p["memory_wasted"]/1024**2:.1f}',
                    "|".join(p.get("issues", [])),
                ])
            w.writerow([])

            # Recommendations
            w.writerow(["=== RECOMMENDATIONS ==="])
            w.writerow(["Priority", "Type", "Namespace", "Target",
                        "Description", "Action",
                        "Current CPU Req", "Recommended CPU Req",
                        "Current Mem Req", "Recommended Mem Req",
                        "Est. Monthly Saving (USD)"])
            for r in self.recommendations:
                w.writerow([
                    r.get("priority"), r.get("type"), r.get("namespace"), r.get("target"),
                    r.get("description", ""), r.get("action", ""),
                    r.get("current_cpu_request", ""), r.get("recommended_cpu_request", ""),
                    r.get("current_mem_request", ""), r.get("recommended_mem_request", ""),
                    f'${r.get("estimated_monthly_saving_usd", 0):.2f}',
                ])
            w.writerow([])

            # Cost summary
            w.writerow(["=== COST SUMMARY ==="])
            cs = self.cost_summary
            w.writerow(["Total CPU Cores Saved", cs.get("total_cpu_cores_saved", 0)])
            w.writerow(["Total Memory Saved (GiB)", cs.get("total_memory_gib_saved", 0)])
            w.writerow(["Estimated Monthly Saving (USD)", f'${cs.get("total_monthly_saving_usd", 0):.2f}'])
            w.writerow(["Estimated Annual Saving (USD)", f'${cs.get("total_annual_saving_usd", 0):.2f}'])

        return path

    # ── JSON ─────────────────────────────────────────────────────────────────

    def generate_json(self) -> str:
        path = os.path.join(REPORT_DIR, f"k8s_cost_report_{_ts()}.json")
        payload = {
            "generated_at": datetime.datetime.utcnow().isoformat() + "Z",
            "cluster_summary": self.analysis.get("cluster", {}),
            "namespaces": self.analysis.get("namespaces", []),
            "pods": self.analysis.get("pods", []),
            "deployments": self.analysis.get("deployments", []),
            "recommendations": self.recommendations,
            "cost_summary": self.cost_summary,
        }
        with open(path, "w") as f:
            json.dump(payload, f, indent=2, default=str)
        return path

    # ── HTML ─────────────────────────────────────────────────────────────────

    def generate_html(self) -> str:
        path = os.path.join(REPORT_DIR, f"k8s_cost_report_{_ts()}.html")
        cs = self.analysis.get("cluster", {})
        cost = self.cost_summary

        pod_rows = ""
        for p in self.analysis.get("pods", []):
            badge_color = "green"
            if p.get("issues"):
                badge_color = "red" if any(i in p["issues"] for i in ["idle_cpu", "overprovisioned_cpu"]) else "orange"
            issues_html = " ".join(
                f'<span class="badge badge-{badge_color}">{i}</span>'
                for i in p.get("issues", [])
            ) or '<span class="badge badge-green">OK</span>'
            pod_rows += f"""
            <tr>
                <td>{p["namespace"]}</td>
                <td>{p["name"]}</td>
                <td>{p["status"]}</td>
                <td>{fmt_cpu(p["cpu_request"])}</td>
                <td>{fmt_cpu(p["cpu_actual"])}</td>
                <td>{p["cpu_util_pct"]}%</td>
                <td>{fmt_mem_mb(p["memory_request"])}</td>
                <td>{fmt_mem_mb(p["memory_actual"])}</td>
                <td>{p["memory_util_pct"]}%</td>
                <td>{issues_html}</td>
            </tr>"""

        rec_rows = ""
        for r in self.recommendations[:20]:
            pclass = {"HIGH": "priority-high", "MEDIUM": "priority-med", "LOW": "priority-low"}.get(r.get("priority",""), "")
            rec_rows += f"""
            <tr>
                <td><span class="{pclass}">{r.get("priority","")}</span></td>
                <td>{r.get("type","")}</td>
                <td>{r.get("namespace","")}</td>
                <td>{r.get("target","")}</td>
                <td class="desc-cell">{r.get("description","")}</td>
                <td>{r.get("current_cpu_request","")}</td>
                <td>{r.get("recommended_cpu_request","")}</td>
                <td>${r.get("estimated_monthly_saving_usd",0):.2f}</td>
            </tr>"""

        ns_rows = ""
        for ns in self.analysis.get("namespaces", []):
            ns_rows += f"""
            <tr>
                <td>{ns["name"]}</td>
                <td>{fmt_cpu(ns["cpu_used"])}</td>
                <td>{fmt_mem_mb(ns["memory_used"])}</td>
            </tr>"""

        html = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Kubernetes Cost Optimization Report</title>
<style>
  @import url('https://fonts.googleapis.com/css2?family=JetBrains+Mono:wght@400;600&family=Inter:wght@300;400;600;700&display=swap');
  :root {{
    --bg: #0a0e1a; --surface: #111827; --surface2: #1a2235;
    --border: #1f2d45; --text: #e2e8f0; --text-dim: #64748b;
    --accent: #38bdf8; --green: #22c55e; --red: #ef4444;
    --orange: #f97316; --purple: #a78bfa;
  }}
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  body {{ background: var(--bg); color: var(--text); font-family: 'Inter', sans-serif; padding: 2rem; }}
  h1 {{ font-size: 2rem; font-weight: 700; color: var(--accent); margin-bottom: 0.25rem; }}
  .subtitle {{ color: var(--text-dim); font-size: 0.9rem; margin-bottom: 2rem; }}
  .grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr)); gap: 1rem; margin-bottom: 2rem; }}
  .card {{ background: var(--surface); border: 1px solid var(--border); border-radius: 10px; padding: 1.25rem; }}
  .card .label {{ color: var(--text-dim); font-size: 0.75rem; text-transform: uppercase; letter-spacing: 0.05em; margin-bottom: 0.5rem; }}
  .card .value {{ font-size: 1.75rem; font-weight: 700; font-family: 'JetBrains Mono', monospace; }}
  .card .value.green {{ color: var(--green); }}
  .card .value.red {{ color: var(--red); }}
  .card .value.blue {{ color: var(--accent); }}
  .card .value.orange {{ color: var(--orange); }}
  h2 {{ font-size: 1.1rem; font-weight: 600; color: var(--accent); margin: 2rem 0 1rem; border-bottom: 1px solid var(--border); padding-bottom: 0.5rem; }}
  table {{ width: 100%; border-collapse: collapse; font-size: 0.82rem; }}
  th {{ background: var(--surface2); color: var(--text-dim); text-align: left; padding: 0.6rem 0.75rem; font-weight: 600; text-transform: uppercase; font-size: 0.7rem; letter-spacing: 0.04em; }}
  td {{ padding: 0.55rem 0.75rem; border-bottom: 1px solid var(--border); vertical-align: top; }}
  tr:hover td {{ background: var(--surface2); }}
  .badge {{ display: inline-block; padding: 0.15rem 0.5rem; border-radius: 9999px; font-size: 0.7rem; font-weight: 600; margin: 0.1rem; }}
  .badge-green {{ background: #052e16; color: #86efac; }}
  .badge-red {{ background: #2d0a0a; color: #fca5a5; }}
  .badge-orange {{ background: #2d1600; color: #fdba74; }}
  .priority-high {{ color: var(--red); font-weight: 700; }}
  .priority-med {{ color: var(--orange); font-weight: 600; }}
  .priority-low {{ color: var(--accent); }}
  .desc-cell {{ max-width: 300px; color: var(--text-dim); font-size: 0.78rem; }}
  .table-wrap {{ overflow-x: auto; background: var(--surface); border: 1px solid var(--border); border-radius: 10px; padding: 0; }}
  .table-wrap table {{ margin: 0; }}
  .saving-highlight {{ font-family: 'JetBrains Mono', monospace; font-weight: 700; color: var(--green); }}
  footer {{ margin-top: 3rem; color: var(--text-dim); font-size: 0.75rem; text-align: center; }}
</style>
</head>
<body>
<h1>Kubernetes Cost Optimization Report</h1>
<div class="subtitle">Generated: {datetime.datetime.utcnow().strftime("%Y-%m-%d %H:%M UTC")} &nbsp;|&nbsp; Pricing: {cost.get("pricing_assumptions",{}).get("provider","GCP")} us-central1</div>

<h2>Cluster Overview</h2>
<div class="grid">
  <div class="card"><div class="label">Total Pods</div><div class="value blue">{cs.get("total_pods",0)}</div></div>
  <div class="card"><div class="label">Running Pods</div><div class="value green">{cs.get("running_pods",0)}</div></div>
  <div class="card"><div class="label">Total Nodes</div><div class="value blue">{cs.get("total_nodes",0)}</div></div>
  <div class="card"><div class="label">Idle Pods</div><div class="value red">{cs.get("idle_count",0)}</div></div>
  <div class="card"><div class="label">Over-Provisioned</div><div class="value orange">{cs.get("overprovisioned_count",0)}</div></div>
  <div class="card"><div class="label">CPU Waste %</div><div class="value red">{cs.get("cpu_waste_pct",0)}%</div></div>
  <div class="card"><div class="label">Mem Waste %</div><div class="value orange">{cs.get("mem_waste_pct",0)}%</div></div>
  <div class="card"><div class="label">Monthly Saving</div><div class="value green saving-highlight">${cost.get("total_monthly_saving_usd",0):.0f}</div></div>
  <div class="card"><div class="label">Annual Saving</div><div class="value green saving-highlight">${cost.get("total_annual_saving_usd",0):.0f}</div></div>
</div>

<h2>Top Recommendations</h2>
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
<thead><tr><th>Namespace</th><th>CPU Used</th><th>Memory Used</th></tr></thead>
<tbody>{ns_rows}</tbody>
</table>
</div>

<footer>Kubernetes Cost Optimization Tool &nbsp;|&nbsp; Pricing assumptions: GCP us-central1 on-demand vCPU $0.03161/hr, RAM $0.00424/GiB-hr</footer>
</body>
</html>"""

        with open(path, "w", encoding="utf-8") as f:
            f.write(html)

        return path
