# Kubernetes Cost Optimizer & FinOps Platform

**Live Interactive Demo (GitHub Pages):** https://nandinikanaujiya.github.io/k8-cost-optimizer/

A Kubernetes FinOps & resource right-sizing platform that inspects cluster workloads, correlates **average & P95 Prometheus telemetry**, detects resource waste and reliability risks (OOM/CPU throttling/BestEffort pods), estimates multi-cloud savings (**GCP / AWS / Azure**), and generates ready-to-apply **Kubernetes YAML Strategic Merge Patches** via both a **Flask Web Dashboard** and a **CLI**.

---

## Architecture

```mermaid
flowchart LR
    K8S["Kubernetes API<br/>(kubeconfig / In-Cluster / Demo)"] --> AN["Resource Analyzer<br/>(Multi-Container + P95 + Node Packing)"]
    PROM["Prometheus API<br/>(5m Avg & 1h-7d P95 PromQL)"] --> AN
    AN --> REC["Recommendation Engine<br/>(Right-Sizing + YAML Patches)"]
    REC --> COST["Multi-Cloud Cost Calculator<br/>(GCP / AWS / Azure)"]
    COST --> API["Flask Web Dashboard & REST API"]
    COST --> CLI["CLI Runner"]
    COST --> REP["Report Exporter<br/>(CSV / JSON / HTML)"]
```

---

## Key Features

- **Multi-Container Pod Aggregation & Complete Unit Parsing** — Aggregates requests/limits across sidecars (`n`, `u`, `m`, cores; `Ki`, `Mi`, `Gi`, `Ti`, `K`, `M`, `G`) and safely matches pod metrics within namespaces.
- **P95-Aware Right-Sizing & Reliability Guardrails** — Uses P95 peak telemetry + configurable headroom (`15%–50%`) to prevent OOMKills and CPU throttling while eliminating over-provisioning.
- **Zero-Double-Counting Multi-Cloud Cost Engine** — Estimates current vs. optimized monthly/annual spend and savings across **GCP**, **AWS**, and **Azure**.
- **Actionable YAML Strategic Merge Patches** — Generates copyable Kubernetes patches and `kubectl patch` / `ResourceQuota` manifests for every finding.
- **Interactive FinOps Web Dashboard** — Cloud provider switcher, lookback window selector (`1h`, `6h`, `24h`, `7d`), headroom simulator slider, namespace/node breakdowns, filterable tables, and one-click CSV/JSON/HTML downloads.
- **Production Deployment Ready** — Includes least-privilege Kubernetes RBAC manifests (`k8s/`), non-root `Dockerfile`, `docker-compose.yml`, `/health` probes, `pytest` suite, and GitHub Actions CI.

---

## Project Structure

```text
k8-cost-optimizer/
├── app.py                          # Flask web dashboard & REST API
├── cli.py                          # CLI analyzer & report generator
├── modules/
│   ├── k8s_client.py               # Kubernetes API client + deterministic demo mode
│   ├── prometheus_collector.py     # PromQL avg & P95 metrics collector
│   ├── analyzer.py                 # Multi-container analyzer, FinOps score, node packing
│   ├── recommendation_engine.py    # Prioritized recommendations & YAML patch builder
│   ├── cost_calculator.py          # GCP / AWS / Azure cost & savings calculator
│   └── report_generator.py         # CSV / JSON / HTML report exporter
├── templates/
│   └── dashboard.html              # Interactive FinOps web dashboard
├── k8s/                            # Production Kubernetes RBAC, Deployment & Service
├── tests/                          # Automated pytest unit & API tests
├── .github/workflows/ci.yml        # GitHub Actions CI pipeline
├── Dockerfile
├── docker-compose.yml
└── requirements.txt
```

---

## Quick Start

### 1. Install Dependencies

```bash
pip install -r requirements.txt
```

### 2. Run the Web Dashboard

```bash
# Instant offline demo mode (deterministic simulated cluster)
DEMO_MODE=true python app.py

# Or connect automatically to default kubeconfig + local Prometheus (falls back to demo if unreachable)
python app.py
```

Open **http://localhost:5000** in your browser.

### 3. Run the CLI

```bash
# Console summary in demo mode with AWS pricing
python cli.py --demo --provider AWS --output console

# Generate CSV, JSON, and HTML reports in ./reports/
python cli.py --demo --provider GCP --window 24h --headroom 30 --output all
```

### 4. Run Tests

```bash
pytest -v
```

### 5. Deploy to Kubernetes

```bash
kubectl apply -f k8s/namespace.yaml
kubectl apply -f k8s/rbac.yaml
kubectl apply -f k8s/deployment.yaml
kubectl apply -f k8s/service.yaml
```

Or run locally with Docker Compose:

```bash
docker compose up --build
```

---

## REST API Endpoints

| Method | Endpoint | Description |
|---|---|---|
| `GET` | `/` | Interactive FinOps Web Dashboard |
| `GET` | `/health` | Readiness/liveness probe (`200 OK`) |
| `GET` | `/api/analysis?provider=GCP&window=24h&headroom=30` | Full cluster, node, namespace, pod, and recommendation analysis |
| `POST` | `/api/simulate` | What-if simulation (`provider`, `window`, `headroom`, `namespace`) |
| `GET` | `/api/patch/<namespace>/<pod>` | Download Kubernetes YAML patch for a recommendation |
| `GET` | `/api/download/{csv,json,html}` | Export analysis report |

---

## Wastage & Risk Thresholds

| Condition | Criteria | Priority |
|---|---|---|
| **Idle** | CPU `< 10m` or Memory `< 30 MiB` (Running) | `HIGH` |
| **OOM / Throttling Risk** | P95 usage `>= 85%` of limit/request | `HIGH` |
| **Over-Provisioned** | Utilization `< 10%` of request | `HIGH` |
| **Underutilized** | Utilization `< 25%` of request | `MEDIUM` |
| **Missing Requests** | BestEffort pod (`cpu=0` or `memory=0`) | `MEDIUM` |
| **Idle Namespace** | Namespace CPU `< 100m` | `LOW` |
