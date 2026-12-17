"""
Resource Analyzer
Compares Kubernetes requests/limits against actual and P95 usage to detect
idle, over-provisioned, underutilized, unrequested, and at-risk workloads.
"""

import logging
import re
from typing import Any, Dict, List

logger = logging.getLogger(__name__)

# Detection thresholds
IDLE_CPU_THRESHOLD = 0.01           # < 10m cores
IDLE_MEM_THRESHOLD = 30 * 1024**2   # < 30 MiB
OVERPROVISIONED_PCT = 10.0          # < 10% of request
UNDERUTILIZED_PCT = 25.0            # < 25% of request
RISK_UTIL_PCT = 85.0                # >= 85% of request or limit

_CPU_UNITS = {
    "n": 1e-9,
    "u": 1e-6,
    "m": 1e-3,
}

_MEM_UNITS = {
    "Ki": 1024,
    "Mi": 1024**2,
    "Gi": 1024**3,
    "Ti": 1024**4,
    "Pi": 1024**5,
    "Ei": 1024**6,
    "K": 1000,
    "M": 1000**2,
    "G": 1000**3,
    "T": 1000**4,
    "P": 1000**5,
    "E": 1000**6,
    "m": 1e-3,
}

# Matches standard K8s ReplicaSet/Pod hash suffixes (e.g. -7d9f8b-x4k2p or -565d847f94-j4n8w or -0)
_POD_SUFFIX_RE = re.compile(r"(?:-[a-z0-9]{6,10})?-[a-z0-9]{5}$|-\d+$")


def parse_cpu(cpu_str: Any) -> float:
    """Convert Kubernetes CPU quantity string to vCPU cores (float)."""
    if cpu_str is None or cpu_str in ("", "0", 0):
        return 0.0
    s = str(cpu_str).strip()
    for suffix, mult in _CPU_UNITS.items():
        if s.endswith(suffix):
            try:
                return float(s[: -len(suffix)]) * mult
            except ValueError:
                return 0.0
    try:
        return float(s)
    except ValueError:
        return 0.0


def parse_memory(mem_str: Any) -> float:
    """Convert Kubernetes memory quantity string to bytes (float)."""
    if mem_str is None or mem_str in ("", "0", 0):
        return 0.0
    s = str(mem_str).strip()
    # Sort longest suffix first so "Mi" matches before "m"
    for suffix, mult in sorted(_MEM_UNITS.items(), key=lambda kv: len(kv[0]), reverse=True):
        if s.endswith(suffix):
            try:
                return float(s[: -len(suffix)]) * mult
            except ValueError:
                return 0.0
    try:
        return float(s)
    except ValueError:
        return 0.0


def _efficiency_grade(score: float) -> str:
    if score >= 85:
        return "A"
    if score >= 70:
        return "B"
    if score >= 55:
        return "C"
    if score >= 40:
        return "D"
    return "F"


class ResourceAnalyzer:
    """Analyzes cluster pods, deployments, namespaces, and nodes."""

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
        pod_cpu_p95 = self.prom.get_pod_cpu_p95() if hasattr(self.prom, "get_pod_cpu_p95") else pod_cpu
        pod_mem_p95 = self.prom.get_pod_memory_p95() if hasattr(self.prom, "get_pod_memory_p95") else pod_mem
        ns_cpu = self.prom.get_namespace_cpu_usage()
        ns_mem = self.prom.get_namespace_memory_usage()

        pod_analysis = self._analyze_pods(pods, pod_cpu, pod_mem, pod_cpu_p95, pod_mem_p95)
        deployment_analysis = self._analyze_deployments(deployments)
        namespace_analysis = self._analyze_namespaces(namespaces, pod_analysis, ns_cpu, ns_mem)
        node_analysis = self._analyze_nodes(nodes, pod_analysis)
        cluster_summary = self._cluster_summary(pods, node_analysis, pod_analysis)

        return {
            "pods": pod_analysis,
            "deployments": deployment_analysis,
            "namespaces": namespace_analysis,
            "nodes": node_analysis,
            "cluster": cluster_summary,
            "metadata": {
                "k8s_connected": bool(getattr(self.k8s, "connected", False)),
                "prometheus_available": bool(getattr(self.prom, "available", False)),
                "window": getattr(self.prom, "window", "24h"),
            },
        }

    def _analyze_pods(
        self,
        pods: List[Dict],
        pod_cpu: Dict[str, float],
        pod_mem: Dict[str, float],
        pod_cpu_p95: Dict[str, float],
        pod_mem_p95: Dict[str, float],
    ) -> List[Dict]:
        results = []
        for pod in pods:
            containers = pod.get("containers", [])
            if not containers:
                continue

            ns = pod["namespace"]
            name = pod["name"]

            # Aggregate requests and limits across ALL containers in the pod
            cpu_req = sum(parse_cpu(c.get("cpu_request", "0")) for c in containers)
            cpu_lim = sum(parse_cpu(c.get("cpu_limit", "0")) for c in containers)
            mem_req = sum(parse_memory(c.get("memory_request", "0")) for c in containers)
            mem_lim = sum(parse_memory(c.get("memory_limit", "0")) for c in containers)

            actual_cpu = self._find_metric(ns, name, pod_cpu)
            actual_mem = self._find_metric(ns, name, pod_mem)
            p95_cpu = max(actual_cpu, self._find_metric(ns, name, pod_cpu_p95))
            p95_mem = max(actual_mem, self._find_metric(ns, name, pod_mem_p95))

            cpu_util_pct = (actual_cpu / cpu_req * 100.0) if cpu_req > 0 else 0.0
            mem_util_pct = (actual_mem / mem_req * 100.0) if mem_req > 0 else 0.0
            cpu_p95_pct = (p95_cpu / cpu_req * 100.0) if cpu_req > 0 else 0.0
            mem_p95_pct = (p95_mem / mem_req * 100.0) if mem_req > 0 else 0.0

            cpu_wasted = max(0.0, cpu_req - actual_cpu)
            mem_wasted = max(0.0, mem_req - actual_mem)

            issues = self._classify_pod_issues(
                status=pod.get("status", "Unknown"),
                cpu_req=cpu_req,
                cpu_lim=cpu_lim,
                actual_cpu=actual_cpu,
                p95_cpu=p95_cpu,
                cpu_util_pct=cpu_util_pct,
                mem_req=mem_req,
                mem_lim=mem_lim,
                actual_mem=actual_mem,
                p95_mem=p95_mem,
                mem_util_pct=mem_util_pct,
            )

            results.append({
                "name": name,
                "namespace": ns,
                "status": pod.get("status", "Unknown"),
                "qos_class": pod.get("qos_class", "Burstable"),
                "node": pod.get("node", ""),
                "owner_kind": pod.get("owner_kind", "Pod"),
                "owner_name": pod.get("owner_name", name),
                "container_count": len(containers),
                "containers": containers,
                "cpu_request": round(cpu_req, 4),
                "cpu_limit": round(cpu_lim, 4),
                "cpu_actual": round(actual_cpu, 4),
                "cpu_p95": round(p95_cpu, 4),
                "cpu_util_pct": round(cpu_util_pct, 1),
                "cpu_p95_pct": round(cpu_p95_pct, 1),
                "cpu_wasted": round(cpu_wasted, 4),
                "memory_request": round(mem_req, 0),
                "memory_limit": round(mem_lim, 0),
                "memory_actual": round(actual_mem, 0),
                "memory_p95": round(p95_mem, 0),
                "memory_util_pct": round(mem_util_pct, 1),
                "memory_p95_pct": round(mem_p95_pct, 1),
                "memory_wasted": round(mem_wasted, 0),
                "issues": issues,
            })
        return results

    @staticmethod
    def _classify_pod_issues(
        status: str,
        cpu_req: float,
        cpu_lim: float,
        actual_cpu: float,
        p95_cpu: float,
        cpu_util_pct: float,
        mem_req: float,
        mem_lim: float,
        actual_mem: float,
        p95_mem: float,
        mem_util_pct: float,
    ) -> List[str]:
        issues: List[str] = []

        if status == "Pending":
            issues.append("pending_pod")

        if cpu_req == 0 or mem_req == 0:
            issues.append("missing_requests")
        if cpu_lim == 0 or mem_lim == 0:
            issues.append("missing_limits")

        if status == "Running":
            if cpu_req > 0:
                if actual_cpu < IDLE_CPU_THRESHOLD:
                    issues.append("idle_cpu")
                elif cpu_util_pct < OVERPROVISIONED_PCT:
                    issues.append("overprovisioned_cpu")
                elif cpu_util_pct < UNDERUTILIZED_PCT:
                    issues.append("underutilized_cpu")
                elif (cpu_lim > 0 and p95_cpu >= cpu_lim * (RISK_UTIL_PCT / 100.0)) or (
                    p95_cpu >= cpu_req * (RISK_UTIL_PCT / 100.0) and cpu_util_pct >= RISK_UTIL_PCT
                ):
                    issues.append("throttling_risk")

            if mem_req > 0:
                if actual_mem < IDLE_MEM_THRESHOLD:
                    issues.append("idle_memory")
                elif mem_util_pct < OVERPROVISIONED_PCT:
                    issues.append("overprovisioned_memory")
                elif mem_util_pct < UNDERUTILIZED_PCT:
                    issues.append("underutilized_memory")
                elif (mem_lim > 0 and p95_mem >= mem_lim * (RISK_UTIL_PCT / 100.0)) or (
                    p95_mem >= mem_req * (RISK_UTIL_PCT / 100.0) and mem_util_pct >= RISK_UTIL_PCT
                ):
                    issues.append("oom_risk")

        return issues

    def _analyze_deployments(self, deployments: List[Dict]) -> List[Dict]:
        results = []
        for dep in deployments:
            replicas = dep.get("replicas", 0)
            available = dep.get("available_replicas", 0)
            ready = dep.get("ready_replicas", 0)
            cpu_reqs = [parse_cpu(c) for c in dep.get("container_cpu_requests", [])]
            mem_reqs = [parse_memory(c) for c in dep.get("container_memory_requests", [])]
            per_replica_cpu = sum(cpu_reqs)
            per_replica_mem = sum(mem_reqs)

            issues = []
            if replicas > 0 and ready == 0:
                issues.append("all_replicas_down")
            elif replicas > 2 and available < replicas * 0.5:
                issues.append("majority_unavailable")
            if replicas > 1 and ready == 0:
                issues.append("idle_deployment")

            results.append({
                "name": dep["name"],
                "namespace": dep["namespace"],
                "replicas": replicas,
                "available_replicas": available,
                "ready_replicas": ready,
                "per_replica_cpu_request": round(per_replica_cpu, 4),
                "per_replica_mem_request": round(per_replica_mem, 0),
                "issues": issues,
            })
        return results

    def _analyze_namespaces(
        self,
        namespaces: List[str],
        pod_analysis: List[Dict],
        ns_cpu: Dict[str, float],
        ns_mem: Dict[str, float],
    ) -> List[Dict]:
        by_ns: Dict[str, Dict[str, float]] = {
            ns: {
                "pod_count": 0,
                "cpu_requested": 0.0,
                "memory_requested": 0.0,
                "cpu_actual": 0.0,
                "memory_actual": 0.0,
                "cpu_wasted": 0.0,
                "memory_wasted": 0.0,
            }
            for ns in namespaces
        }
        for pod in pod_analysis:
            ns = pod["namespace"]
            bucket = by_ns.setdefault(ns, {
                "pod_count": 0,
                "cpu_requested": 0.0,
                "memory_requested": 0.0,
                "cpu_actual": 0.0,
                "memory_actual": 0.0,
                "cpu_wasted": 0.0,
                "memory_wasted": 0.0,
            })
            bucket["pod_count"] += 1
            bucket["cpu_requested"] += pod["cpu_request"]
            bucket["memory_requested"] += pod["memory_request"]
            bucket["cpu_actual"] += pod["cpu_actual"]
            bucket["memory_actual"] += pod["memory_actual"]
            bucket["cpu_wasted"] += pod["cpu_wasted"]
            bucket["memory_wasted"] += pod["memory_wasted"]

        results = []
        for ns, agg in by_ns.items():
            cpu_used = ns_cpu.get(ns, agg["cpu_actual"])
            mem_used = ns_mem.get(ns, agg["memory_actual"])
            results.append({
                "name": ns,
                "pod_count": int(agg["pod_count"]),
                "cpu_requested": round(agg["cpu_requested"], 4),
                "cpu_used": round(cpu_used, 4),
                "cpu_wasted": round(agg["cpu_wasted"], 4),
                "memory_requested": round(agg["memory_requested"], 0),
                "memory_used": round(mem_used, 0),
                "memory_wasted": round(agg["memory_wasted"], 0),
            })
        return sorted(results, key=lambda x: x["cpu_requested"], reverse=True)

    def _analyze_nodes(self, nodes: List[Dict], pod_analysis: List[Dict]) -> List[Dict]:
        pods_by_node: Dict[str, List[Dict]] = {}
        for pod in pod_analysis:
            node_name = pod.get("node") or "unscheduled"
            pods_by_node.setdefault(node_name, []).append(pod)

        results = []
        for node in nodes:
            name = node["name"]
            cpu_alloc = parse_cpu(node.get("cpu_allocatable", "0"))
            mem_alloc = parse_memory(node.get("memory_allocatable", "0"))
            node_pods = pods_by_node.get(name, [])
            cpu_req = sum(p["cpu_request"] for p in node_pods)
            mem_req = sum(p["memory_request"] for p in node_pods)
            cpu_act = sum(p["cpu_actual"] for p in node_pods)
            mem_act = sum(p["memory_actual"] for p in node_pods)

            results.append({
                "name": name,
                "instance_type": node.get("instance_type", "standard"),
                "ready": node.get("ready", True),
                "pod_count": len(node_pods),
                "cpu_allocatable": round(cpu_alloc, 3),
                "cpu_requested": round(cpu_req, 3),
                "cpu_actual": round(cpu_act, 3),
                "cpu_requested_pct": round((cpu_req / cpu_alloc * 100.0) if cpu_alloc > 0 else 0.0, 1),
                "cpu_actual_pct": round((cpu_act / cpu_alloc * 100.0) if cpu_alloc > 0 else 0.0, 1),
                "memory_allocatable": round(mem_alloc, 0),
                "memory_requested": round(mem_req, 0),
                "memory_actual": round(mem_act, 0),
                "mem_requested_pct": round((mem_req / mem_alloc * 100.0) if mem_alloc > 0 else 0.0, 1),
                "mem_actual_pct": round((mem_act / mem_alloc * 100.0) if mem_alloc > 0 else 0.0, 1),
            })
        return results

    def _cluster_summary(
        self,
        pods: List[Dict],
        node_analysis: List[Dict],
        pod_analysis: List[Dict],
    ) -> Dict[str, Any]:
        total_cpu_req = sum(p["cpu_request"] for p in pod_analysis)
        total_mem_req = sum(p["memory_request"] for p in pod_analysis)
        total_cpu_actual = sum(p["cpu_actual"] for p in pod_analysis)
        total_mem_actual = sum(p["memory_actual"] for p in pod_analysis)
        total_cpu_wasted = sum(p["cpu_wasted"] for p in pod_analysis)
        total_mem_wasted = sum(p["memory_wasted"] for p in pod_analysis)

        node_cpu = sum(n["cpu_allocatable"] for n in node_analysis)
        node_mem = sum(n["memory_allocatable"] for n in node_analysis)

        underutil_pods = [
            p for p in pod_analysis
            if any(i in p["issues"] for i in (
                "underutilized_cpu", "underutilized_memory",
                "idle_cpu", "idle_memory",
                "overprovisioned_cpu", "overprovisioned_memory",
            ))
        ]
        idle_pods = [p for p in pod_analysis if "idle_cpu" in p["issues"] or "idle_memory" in p["issues"]]
        overprov_pods = [
            p for p in pod_analysis
            if "overprovisioned_cpu" in p["issues"] or "overprovisioned_memory" in p["issues"]
        ]
        at_risk_pods = [
            p for p in pod_analysis
            if "oom_risk" in p["issues"] or "throttling_risk" in p["issues"] or "missing_requests" in p["issues"]
        ]

        cpu_waste_pct = (total_cpu_wasted / total_cpu_req * 100.0) if total_cpu_req > 0 else 0.0
        mem_waste_pct = (total_mem_wasted / total_mem_req * 100.0) if total_mem_req > 0 else 0.0

        # FinOps Efficiency Score (0 - 100):
        # 50% CPU utilization alignment + 35% Mem utilization alignment + 15% governance/request hygiene
        cpu_eff = max(0.0, 100.0 - cpu_waste_pct)
        mem_eff = max(0.0, 100.0 - mem_waste_pct)
        req_hygiene = (
            sum(1 for p in pod_analysis if "missing_requests" not in p["issues"]) / len(pod_analysis) * 100.0
            if pod_analysis else 100.0
        )
        efficiency_score = round(0.45 * cpu_eff + 0.40 * mem_eff + 0.15 * req_hygiene, 1)

        return {
            "total_pods": len(pods),
            "running_pods": sum(1 for p in pods if p.get("status") == "Running"),
            "pending_pods": sum(1 for p in pods if p.get("status") == "Pending"),
            "total_nodes": len(node_analysis),
            "total_cpu_requested": round(total_cpu_req, 3),
            "total_mem_requested": round(total_mem_req, 0),
            "total_cpu_actual": round(total_cpu_actual, 3),
            "total_mem_actual": round(total_mem_actual, 0),
            "total_cpu_wasted": round(total_cpu_wasted, 3),
            "total_mem_wasted": round(total_mem_wasted, 0),
            "cluster_cpu_allocatable": round(node_cpu, 2),
            "cluster_mem_allocatable": round(node_mem, 0),
            "cpu_waste_pct": round(cpu_waste_pct, 1),
            "mem_waste_pct": round(mem_waste_pct, 1),
            "efficiency_score": efficiency_score,
            "efficiency_grade": _efficiency_grade(efficiency_score),
            "underutilized_count": len(underutil_pods),
            "idle_count": len(idle_pods),
            "overprovisioned_count": len(overprov_pods),
            "at_risk_count": len(at_risk_pods),
        }

    @staticmethod
    def _find_metric(namespace: str, pod_name: str, metric_dict: Dict[str, float]) -> float:
        """
        Match a pod's metric safely within its namespace:
        1) Exact 'namespace/pod_name'
        2) Exact 'namespace/workload_base' (stripping ReplicaSet/StatefulSet suffixes)
        3) Longest prefix match inside the same namespace
        """
        exact_key = f"{namespace}/{pod_name}"
        if exact_key in metric_dict:
            return metric_dict[exact_key]

        base_name = _POD_SUFFIX_RE.sub("", pod_name)
        base_key = f"{namespace}/{base_name}"
        if base_key in metric_dict:
            return metric_dict[base_key]

        ns_prefix = f"{namespace}/"
        best_match = None
        best_len = -1
        for key, value in metric_dict.items():
            if not key.startswith(ns_prefix):
                continue
            metric_pod = key[len(ns_prefix):]
            if pod_name.startswith(metric_pod) and len(metric_pod) > best_len:
                best_match = value
                best_len = len(metric_pod)

        return best_match if best_match is not None else 0.0
