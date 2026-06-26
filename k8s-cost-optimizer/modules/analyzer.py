"""
Resource Analyzer
Compares requests/limits vs actual usage and detects wastage patterns.
"""

import logging
import re
from typing import Dict, List, Any

logger = logging.getLogger(__name__)


def parse_cpu(cpu_str: str) -> float:
    """Convert CPU string to cores (float). '500m' -> 0.5, '2' -> 2.0"""
    if not cpu_str or cpu_str in ("0", ""):
        return 0.0
    s = str(cpu_str).strip()
    if s.endswith("m"):
        return float(s[:-1]) / 1000.0
    try:
        return float(s)
    except ValueError:
        return 0.0


def parse_memory(mem_str: str) -> float:
    """Convert memory string to bytes (float)."""
    if not mem_str or mem_str in ("0", ""):
        return 0.0
    s = str(mem_str).strip()
    units = {
        "Ki": 1024, "Mi": 1024**2, "Gi": 1024**3,
        "K": 1000, "M": 1000**2, "G": 1000**3,
    }
    for suffix, mult in units.items():
        if s.endswith(suffix):
            try:
                return float(s[:-len(suffix)]) * mult
            except ValueError:
                return 0.0
    try:
        return float(s)
    except ValueError:
        return 0.0


IDLE_CPU_THRESHOLD = 0.01       # < 10m cores
UNDERUTILIZED_CPU_PCT = 0.25    # using < 25% of request
OVERPROVISIONED_CPU_PCT = 0.10  # using < 10% of request (extreme)
IDLE_MEM_THRESHOLD = 30 * 1024 * 1024  # < 30 MiB
UNDERUTILIZED_MEM_PCT = 0.25
OVERPROVISIONED_MEM_PCT = 0.10


class ResourceAnalyzer:
    def __init__(self, k8s_client, prometheus_collector):
        self.k8s = k8s_client
        self.prom = prometheus_collector

    def analyze(self) -> Dict[str, Any]:
        pods = self.k8s.get_pods()
        deployments = self.k8s.get_deployments()
        namespaces = self.k8s.get_namespaces()
        nodes = self.k8s.get_nodes()

        pod_cpu = self.prom.get_pod_cpu_usage()
        pod_mem = self.prom.get_pod_memory_usage()
        ns_cpu = self.prom.get_namespace_cpu_usage()
        ns_mem = self.prom.get_namespace_memory_usage()

        pod_analysis = self._analyze_pods(pods, pod_cpu, pod_mem)
        deployment_analysis = self._analyze_deployments(deployments)
        namespace_analysis = self._analyze_namespaces(namespaces, ns_cpu, ns_mem)
        cluster_summary = self._cluster_summary(pods, nodes, pod_analysis, ns_cpu, ns_mem)

        return {
            "pods": pod_analysis,
            "deployments": deployment_analysis,
            "namespaces": namespace_analysis,
            "cluster": cluster_summary,
            "nodes": nodes,
        }

    def _analyze_pods(self, pods, pod_cpu, pod_mem) -> List[Dict]:
        results = []
        for pod in pods:
            key = f"{pod['namespace']}/{pod['name']}"
            # Use first container's requests/limits as representative
            containers = pod.get("containers", [])
            if not containers:
                continue
            c = containers[0]

            cpu_req = parse_cpu(c.get("cpu_request", "0"))
            cpu_lim = parse_cpu(c.get("cpu_limit", "0"))
            mem_req = parse_memory(c.get("memory_request", "0"))
            mem_lim = parse_memory(c.get("memory_limit", "0"))

            # Find actual usage via exact or partial key match
            actual_cpu = self._find_metric(key, pod_cpu)
            actual_mem = self._find_metric(key, pod_mem)

            cpu_util_pct = (actual_cpu / cpu_req * 100) if cpu_req > 0 else 0
            mem_util_pct = (actual_mem / mem_req * 100) if mem_req > 0 else 0

            cpu_wasted = max(0, cpu_req - actual_cpu)
            mem_wasted = max(0, mem_req - actual_mem)

            # Classify
            issues = []
            if actual_cpu < IDLE_CPU_THRESHOLD and pod["status"] == "Running":
                issues.append("idle_cpu")
            elif cpu_req > 0 and cpu_util_pct < OVERPROVISIONED_CPU_PCT * 100:
                issues.append("overprovisioned_cpu")
            elif cpu_req > 0 and cpu_util_pct < UNDERUTILIZED_CPU_PCT * 100:
                issues.append("underutilized_cpu")

            if actual_mem < IDLE_MEM_THRESHOLD and pod["status"] == "Running":
                issues.append("idle_memory")
            elif mem_req > 0 and mem_util_pct < OVERPROVISIONED_MEM_PCT * 100:
                issues.append("overprovisioned_memory")
            elif mem_req > 0 and mem_util_pct < UNDERUTILIZED_MEM_PCT * 100:
                issues.append("underutilized_memory")

            if pod["status"] == "Pending":
                issues.append("pending_pod")

            results.append({
                "name": pod["name"],
                "namespace": pod["namespace"],
                "status": pod["status"],
                "node": pod.get("node", ""),
                "cpu_request": cpu_req,
                "cpu_limit": cpu_lim,
                "cpu_actual": actual_cpu,
                "cpu_util_pct": round(cpu_util_pct, 1),
                "cpu_wasted": round(cpu_wasted, 4),
                "memory_request": mem_req,
                "memory_limit": mem_lim,
                "memory_actual": actual_mem,
                "memory_util_pct": round(mem_util_pct, 1),
                "memory_wasted": round(mem_wasted, 0),
                "issues": issues,
            })
        return results

    def _analyze_deployments(self, deployments) -> List[Dict]:
        results = []
        for d in deployments:
            replicas = d.get("replicas", 0)
            available = d.get("available_replicas", 0)
            ready = d.get("ready_replicas", 0)
            issues = []
            if replicas > 0 and ready == 0:
                issues.append("all_replicas_down")
            elif replicas > 2 and available < replicas * 0.5:
                issues.append("majority_unavailable")
            if replicas > 1 and ready == 0:
                issues.append("idle_deployment")
            results.append({**d, "issues": issues})
        return results

    def _analyze_namespaces(self, namespaces, ns_cpu, ns_mem) -> List[Dict]:
        results = []
        for ns in namespaces:
            cpu_used = ns_cpu.get(ns, 0)
            mem_used = ns_mem.get(ns, 0)
            results.append({
                "name": ns,
                "cpu_used": round(cpu_used, 4),
                "memory_used": round(mem_used, 0),
            })
        return sorted(results, key=lambda x: x["cpu_used"], reverse=True)

    def _cluster_summary(self, pods, nodes, pod_analysis, ns_cpu, ns_mem) -> Dict:
        total_cpu_req = sum(p["cpu_request"] for p in pod_analysis)
        total_mem_req = sum(p["memory_request"] for p in pod_analysis)
        total_cpu_actual = sum(p["cpu_actual"] for p in pod_analysis)
        total_mem_actual = sum(p["memory_actual"] for p in pod_analysis)
        total_cpu_wasted = sum(p["cpu_wasted"] for p in pod_analysis)
        total_mem_wasted = sum(p["memory_wasted"] for p in pod_analysis)

        node_cpu = sum(parse_cpu(n["cpu_allocatable"]) for n in nodes)
        node_mem = sum(parse_memory(n["memory_allocatable"]) for n in nodes)

        underutil_pods = [p for p in pod_analysis if any(
            i in p["issues"] for i in ["underutilized_cpu", "idle_cpu", "overprovisioned_cpu"])]
        idle_pods = [p for p in pod_analysis if "idle_cpu" in p["issues"]]
        overprov_pods = [p for p in pod_analysis if "overprovisioned_cpu" in p["issues"] or "overprovisioned_memory" in p["issues"]]

        return {
            "total_pods": len(pods),
            "running_pods": sum(1 for p in pods if p.get("status") == "Running"),
            "total_nodes": len(nodes),
            "total_cpu_requested": round(total_cpu_req, 3),
            "total_mem_requested": round(total_mem_req, 0),
            "total_cpu_actual": round(total_cpu_actual, 3),
            "total_mem_actual": round(total_mem_actual, 0),
            "total_cpu_wasted": round(total_cpu_wasted, 3),
            "total_mem_wasted": round(total_mem_wasted, 0),
            "cluster_cpu_allocatable": round(node_cpu, 2),
            "cluster_mem_allocatable": round(node_mem, 0),
            "cpu_waste_pct": round(total_cpu_wasted / total_cpu_req * 100, 1) if total_cpu_req > 0 else 0,
            "mem_waste_pct": round(total_mem_wasted / total_mem_req * 100, 1) if total_mem_req > 0 else 0,
            "underutilized_count": len(underutil_pods),
            "idle_count": len(idle_pods),
            "overprovisioned_count": len(overprov_pods),
        }

    def _find_metric(self, key: str, metric_dict: Dict) -> float:
        """Find metric by exact key or partial name match."""
        if key in metric_dict:
            return metric_dict[key]
        # Try partial match (pod name prefix)
        pod_name = key.split("/")[-1]
        for k, v in metric_dict.items():
            if pod_name in k or k.endswith(pod_name):
                return v
        return 0.0
