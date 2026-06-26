"""
Prometheus Metrics Collector
Collects CPU, memory, and resource utilization metrics from Prometheus.
"""

import logging
import random
import requests
from typing import Optional, Dict, Any

logger = logging.getLogger(__name__)


class PrometheusCollector:
    def __init__(self, prometheus_url: str = "http://localhost:9090"):
        self.prometheus_url = prometheus_url.rstrip("/")
        self.available = self._check_connection()

    def _check_connection(self) -> bool:
        try:
            resp = requests.get(f"{self.prometheus_url}/api/v1/query",
                                params={"query": "up"}, timeout=5)
            if resp.status_code == 200:
                logger.info(f"Connected to Prometheus at {self.prometheus_url}")
                return True
        except Exception as e:
            logger.warning(f"Prometheus unavailable ({e}). Using simulated metrics.")
        return False

    def query(self, promql: str) -> Optional[list]:
        if not self.available:
            return None
        try:
            resp = requests.get(f"{self.prometheus_url}/api/v1/query",
                                params={"query": promql}, timeout=10)
            data = resp.json()
            if data.get("status") == "success":
                return data["data"]["result"]
        except Exception as e:
            logger.error(f"Prometheus query error: {e}")
        return None

    # ── Pod-level metrics ──────────────────────────────────────────────────

    def get_pod_cpu_usage(self) -> Dict[str, float]:
        """Returns {pod_name: cpu_cores_avg_5m}"""
        results = self.query(
            'avg by (pod, namespace) (rate(container_cpu_usage_seconds_total{container!=""}[5m]))'
        )
        if results:
            return {f"{r['metric'].get('namespace','')}/{r['metric'].get('pod','')}":
                    float(r["value"][1]) for r in results}
        return self._mock_pod_cpu_usage()

    def get_pod_memory_usage(self) -> Dict[str, float]:
        """Returns {pod_name: memory_bytes}"""
        results = self.query(
            'avg by (pod, namespace) (container_memory_working_set_bytes{container!=""})'
        )
        if results:
            return {f"{r['metric'].get('namespace','')}/{r['metric'].get('pod','')}":
                    float(r["value"][1]) for r in results}
        return self._mock_pod_memory_usage()

    def get_namespace_cpu_usage(self) -> Dict[str, float]:
        """Returns {namespace: total_cpu_cores}"""
        results = self.query(
            'sum by (namespace) (rate(container_cpu_usage_seconds_total{container!=""}[5m]))'
        )
        if results:
            return {r["metric"].get("namespace", ""): float(r["value"][1]) for r in results}
        return self._mock_namespace_cpu()

    def get_namespace_memory_usage(self) -> Dict[str, float]:
        """Returns {namespace: total_memory_bytes}"""
        results = self.query(
            'sum by (namespace) (container_memory_working_set_bytes{container!=""})'
        )
        if results:
            return {r["metric"].get("namespace", ""): float(r["value"][1]) for r in results}
        return self._mock_namespace_memory()

    # ── Mock data ──────────────────────────────────────────────────────────

    def _mock_pod_cpu_usage(self) -> Dict[str, float]:
        """Simulate realistic CPU usage — some pods underutilized."""
        random.seed(42)
        pods = {
            "production/api-server": 0.18,
            "production/payment-service": 0.35,
            "production/user-auth": 0.04,       # underutilized
            "production/notification-svc": 0.01,  # nearly idle
            "production/cache-redis": 0.12,
            "staging/api-server-staging": 0.02,  # idle
            "staging/test-runner": 0.00,          # completely idle
            "staging/mock-backend": 0.03,
            "development/dev-api": 0.01,
            "development/dev-frontend": 0.01,
            "development/dev-db": 0.05,
            "monitoring/prometheus": 0.08,
            "monitoring/grafana": 0.03,
            "monitoring/alertmanager": 0.01,
            "default/nginx-ingress": 0.06,
            "default/cert-manager": 0.01,
            "kube-system/coredns": 0.02,
            "kube-system/kube-proxy": 0.01,
            "kube-system/metrics-server": 0.02,
        }
        return pods

    def _mock_pod_memory_usage(self) -> Dict[str, float]:
        """Simulate realistic memory usage in bytes."""
        return {
            "production/api-server": 180 * 1024 * 1024,
            "production/payment-service": 310 * 1024 * 1024,
            "production/user-auth": 45 * 1024 * 1024,       # underutilized
            "production/notification-svc": 20 * 1024 * 1024,  # very low
            "production/cache-redis": 420 * 1024 * 1024,
            "staging/api-server-staging": 30 * 1024 * 1024,
            "staging/test-runner": 10 * 1024 * 1024,
            "staging/mock-backend": 25 * 1024 * 1024,
            "development/dev-api": 22 * 1024 * 1024,
            "development/dev-frontend": 18 * 1024 * 1024,
            "development/dev-db": 80 * 1024 * 1024,
            "monitoring/prometheus": 350 * 1024 * 1024,
            "monitoring/grafana": 120 * 1024 * 1024,
            "monitoring/alertmanager": 40 * 1024 * 1024,
            "default/nginx-ingress": 65 * 1024 * 1024,
            "default/cert-manager": 30 * 1024 * 1024,
            "kube-system/coredns": 25 * 1024 * 1024,
            "kube-system/kube-proxy": 15 * 1024 * 1024,
            "kube-system/metrics-server": 20 * 1024 * 1024,
        }

    def _mock_namespace_cpu(self) -> Dict[str, float]:
        return {
            "production": 0.70,
            "staging": 0.05,
            "development": 0.07,
            "monitoring": 0.14,
            "default": 0.07,
            "kube-system": 0.05,
        }

    def _mock_namespace_memory(self) -> Dict[str, float]:
        mb = 1024 * 1024
        return {
            "production": 975 * mb,
            "staging": 65 * mb,
            "development": 120 * mb,
            "monitoring": 510 * mb,
            "default": 95 * mb,
            "kube-system": 60 * mb,
        }
