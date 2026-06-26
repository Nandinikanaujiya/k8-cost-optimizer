# ☸ Kubernetes Cost Optimization Tool

A production-ready Python tool to analyze Kubernetes cluster resource utilization, detect wastage, generate optimization recommendations, and estimate cloud cost savings.

---

## Features

- **Kubernetes Client** — Connects to any cluster via kubeconfig or in-cluster config; falls back to realistic mock data for offline demo
- **Prometheus Integration** — Collects CPU & memory metrics at pod and namespace level; falls back to simulated metrics
- **Resource Analyzer** — Compares requests vs actual usage; detects idle, underutilized, and over-provisioned workloads
- **Recommendation Engine** — Generates prioritized (HIGH / MEDIUM / LOW) actionable recommendations
- **Cost Calculator** — Estimates monthly & annual savings for GCP, AWS, and Azure
- **Report Generator** — Exports CSV, JSON, and styled HTML reports
- **Web Dashboard** — Flask-based real-time dashboard with charts, tables, and download buttons

---

## Project Structure

```
k8s-cost-optimizer/
├── app.py                          # Flask web dashboard entry point
├── cli.py                          # CLI runner
├── requirements.txt
├── modules/
│   ├── k8s_client.py               # Kubernetes Python client wrapper
│   ├── prometheus_collector.py     # Prometheus API metrics collector
│   ├── analyzer.py                 # Resource analysis engine
│   ├── recommendation_engine.py    # Optimization recommendation generator
│   ├── cost_calculator.py          # Cloud cost savings estimator
│   └── report_generator.py         # CSV / JSON / HTML report generator
├── templates/
│   └── dashboard.html              # Flask dashboard UI
└── reports/                        # Generated reports output directory
```

---

## Quick Start

### 1. Install dependencies

```bash
pip install -r requirements.txt
```

### 2. Run the web dashboard

```bash
# Using default kubeconfig + local Prometheus
python app.py

# With custom settings
PROMETHEUS_URL=http://prometheus:9090 CLOUD_PROVIDER=AWS python app.py
```

Open **http://localhost:5000** in your browser.

### 3. Run CLI reports

```bash
# Generate all report formats (CSV + JSON + HTML)
python cli.py --output all

# Console-only summary
python cli.py --output console

# Custom settings
python cli.py \
  --prometheus-url http://prometheus.monitoring.svc:9090 \
  --provider AWS \
  --output html
```

---

## Environment Variables

| Variable | Default | Description |
|---|---|---|
| `PROMETHEUS_URL` | `http://localhost:9090` | Prometheus server URL |
| `KUBECONFIG` | `~/.kube/config` | Path to kubeconfig file |
| `IN_CLUSTER` | `false` | Set `true` when running inside a pod |
| `CLOUD_PROVIDER` | `GCP` | Pricing provider: `GCP`, `AWS`, or `Azure` |

---

## Cloud Pricing Assumptions

| Provider | CPU (per vCPU-hour) | Memory (per GiB-hour) |
|---|---|---|
| GCP (n2, us-central1) | $0.031611 | $0.004237 |
| AWS (c5, us-east-1) | $0.034000 | $0.004500 |
| Azure (D-series) | $0.033000 | $0.004400 |

---

## Wastage Detection Thresholds

| Condition | CPU | Memory |
|---|---|---|
| **Idle** | < 10m cores | < 30 MiB |
| **Over-provisioned** | < 10% of request | < 10% of request |
| **Underutilized** | < 25% of request | < 25% of request |

---

## Dashboard Sections

1. **Cluster Overview** — Pod counts, node count, waste percentages
2. **Estimated Cost Savings** — Monthly/annual savings by cloud provider
3. **Namespace Charts** — CPU and memory usage per namespace
4. **Recommendations** — Prioritized list with current vs recommended values
5. **Pod Utilization** — Per-pod CPU/memory request vs actual with visual bars
6. **Deployments** — Replica health and idle deployment detection

---

## Demo Mode

When no Kubernetes cluster or Prometheus instance is reachable, the tool automatically uses realistic mock data simulating a multi-namespace cluster with intentional inefficiencies (idle pods, over-provisioned workloads, broken deployments) — perfect for demos and evaluation.
