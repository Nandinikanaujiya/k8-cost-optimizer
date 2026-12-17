"""
Prometheus Metrics Collector
Collects average and P95 CPU/memory utilization metrics from Prometheus.
"""

import logging
from typing import Dict, Optional

import requests

logger = logging.getLogger(__name__)

VALID_WINDOWS = {"1h", "6h", "24h", "7d"}
WINDOW_MULTIPLIERS = {
    "1h": 0.92,
    "6h": 0.96,
    "24h": 1.00,
    "7d": 1.08,
}


class PrometheusCollector:
    """Queries Prometheus HTTP API for pod/namespace resource metrics with demo fallback."""

    def __init__(
        self,
        prometheus_url: str = "http://localhost:9090",
        window: str = "24h",
        demo_mode: bool = False,
    ):
        self.prometheus_url = prometheus_url.rstrip("/")
        self.window = window if window in VALID_WINDOWS else "24h"
        self.demo_mode = demo_mode
        self.available = False if self.demo_mode else self._check_connection()

    def _check_connection(self) -> bool:
        try:
            resp = requests.get(
                f"{self.prometheus_url}/api/v1/query",
                params={"query": "up"},
                timeout=1.5,
            )
            if resp.status_code == 200:
                logger.info("Connected to Prometheus at %s", self.prometheus_url)
                return True
        except Exception as exc:
            logger.warning("Prometheus unavailable (%s). Using simulated metrics.", exc)
        return False

    def query(self, promql: str) -> Optional[list]:
        if not self.available:
            return None
        try:
            resp = requests.get(
                f"{self.prometheus_url}/api/v1/query",
                params={"query": promql},
                timeout=5,
            )
            data = resp.json()
            if data.get("status") == "success":
                return data["data"]["result"]
        except Exception as exc:
            logger.error("Prometheus query error: %s", exc)
        return None

    # ── Pod-level metrics ──────────────────────────────────────────────────

    def get_pod_cpu_usage(self) -> Dict[str, float]:
        """Returns {namespace/pod: cpu_cores_avg_5m} summed across containers."""
        results = self.query(
            'sum by (pod, namespace) (rate(container_cpu_usage_seconds_total{container!="",container!="POD"}[5m]))'
        )
        if results:
            return {
                f"{r['metric'].get('namespace', '')}/{r['metric'].get('pod', '')}": float(r["value"][1])
                for r in results
            }
        return self._mock_pod_cpu_usage()

    def get_pod_cpu_p95(self) -> Dict[str, float]:
        """Returns {namespace/pod: cpu_cores_p95} over the configured window."""
        results = self.query(
            f'quantile_over_time(0.95, sum by (pod, namespace) '
            f'(rate(container_cpu_usage_seconds_total{{container!="",container!="POD"}}[5m]))[{self.window}:5m])'
        )
        if results:
            return {
                f"{r['metric'].get('namespace', '')}/{r['metric'].get('pod', '')}": float(r["value"][1])
                for r in results
            }
        mult = WINDOW_MULTIPLIERS.get(self.window, 1.0)
        return {k: round(v * 1.25 * mult, 4) for k, v in self._mock_pod_cpu_usage().items()}

    def get_pod_memory_usage(self) -> Dict[str, float]:
        """Returns {namespace/pod: memory_bytes} summed across containers."""
        results = self.query(
            'sum by (pod, namespace) (container_memory_working_set_bytes{container!="",container!="POD"})'
        )
        if results:
            return {
                f"{r['metric'].get('namespace', '')}/{r['metric'].get('pod', '')}": float(r["value"][1])
                for r in results
            }
        return self._mock_pod_memory_usage()

    def get_pod_memory_p95(self) -> Dict[str, float]:
        """Returns {namespace/pod: memory_bytes_p95} over the configured window."""
        results = self.query(
            f'quantile_over_time(0.95, sum by (pod, namespace) '
            f'(container_memory_working_set_bytes{{container!="",container!="POD"}})[{self.window}:5m])'
        )
        if results:
            return {
                f"{r['metric'].get('namespace', '')}/{r['metric'].get('pod', '')}": float(r["value"][1])
                for r in results
            }
        mult = WINDOW_MULTIPLIERS.get(self.window, 1.0)
        return {k: round(v * 1.15 * mult, 0) for k, v in self._mock_pod_memory_usage().items()}

    def get_namespace_cpu_usage(self) -> Dict[str, float]:
        """Returns {namespace: total_cpu_cores}."""
        results = self.query(
            'sum by (namespace) (rate(container_cpu_usage_seconds_total{container!="",container!="POD"}[5m]))'
        )
        if results:
            return {r["metric"].get("namespace", ""): float(r["value"][1]) for r in results}
        return self._aggregate_by_namespace(self._mock_pod_cpu_usage())

    def get_namespace_memory_usage(self) -> Dict[str, float]:
        """Returns {namespace: total_memory_bytes}."""
        results = self.query(
            'sum by (namespace) (container_memory_working_set_bytes{container!="",container!="POD"})'
        )
        if results:
            return {r["metric"].get("namespace", ""): float(r["value"][1]) for r in results}
        return self._aggregate_by_namespace(self._mock_pod_memory_usage())

    @staticmethod
    def _aggregate_by_namespace(pod_metrics: Dict[str, float]) -> Dict[str, float]:
        totals: Dict[str, float] = {}
        for key, value in pod_metrics.items():
            ns = key.split("/", 1)[0]
            totals[ns] = totals.get(ns, 0.0) + value
        return totals

    # ── Deterministic simulated metrics ────────────────────────────────────

    def _mock_pod_cpu_usage(self) -> Dict[str, float]:
        return {
            "production/api-server": 0.24,          # 48% of 500m (healthy)
            "production/payment-service": 0.28,     # 56% of 500m (healthy Guaranteed QoS)
            "production/user-auth": 0.04,           # 4% of 1000m (severely overprovisioned)
            "production/notification-svc": 0.00,    # pending / idle
            "production/cache-redis": 0.22,         # 44% of 500m total across 2 containers
            "production/checkout-worker": 0.23,     # 92% of 250m (throttling risk!)
            "staging/api-server-staging": 0.03,     # 6% of 500m (overprovisioned)
            "staging/test-runner": 0.002,           # <10m (idle)
            "staging/mock-backend": 0.04,           # 16% of 250m (underutilized)
            "development/dev-api": 0.02,            # 4% of 500m (overprovisioned)
            "development/dev-frontend": 0.04,       # 16% of 250m (underutilized)
            "development/legacy-worker": 0.08,      # BestEffort (missing requests!)
            "monitoring/prometheus": 0.26,          # 52% of 500m (healthy)
            "monitoring/grafana": 0.05,             # 20% of 250m (underutilized)
            "monitoring/alertmanager": 0.015,       # 15% of 100m (underutilized)
            "default/nginx-ingress": 0.11,          # 22% of 500m (underutilized)
            "default/cert-manager": 0.025,          # 12.5% of 200m (underutilized)
            "kube-system/coredns": 0.035,           # 35% of 100m (healthy)
            "kube-system/metrics-server": 0.030,    # 30% of 100m (healthy)
        }

    def _mock_pod_memory_usage(self) -> Dict[str, float]:
        mb = 1024 * 1024
        return {
            "production/api-server": 260 * mb,
            "production/payment-service": 300 * mb,
            "production/user-auth": 64 * mb,
            "production/notification-svc": 0.0,
            "production/cache-redis": 640 * mb,
            "production/checkout-worker": 236 * mb,   # 92% of 256Mi (OOM risk!)
            "staging/api-server-staging": 75 * mb,
            "staging/test-runner": 14 * mb,         # <30Mi (idle)
            "staging/mock-backend": 48 * mb,
            "development/dev-api": 42 * mb,
            "development/dev-frontend": 65 * mb,
            "development/legacy-worker": 110 * mb,
            "monitoring/prometheus": 680 * mb,
            "monitoring/grafana": 115 * mb,
            "monitoring/alertmanager": 45 * mb,
            "default/nginx-ingress": 110 * mb,
            "default/cert-manager": 48 * mb,
            "kube-system/coredns": 54 * mb,
            "kube-system/metrics-server": 72 * mb,
        }
