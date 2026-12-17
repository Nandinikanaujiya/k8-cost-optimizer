"""
Recommendation Engine
Generates prioritized, non-double-counted optimization recommendations and
ready-to-apply Kubernetes YAML Strategic Merge Patches.
"""

from typing import Any, Dict, List

from modules.cost_calculator import CostCalculator

PRIORITY_HIGH = "HIGH"
PRIORITY_MEDIUM = "MEDIUM"
PRIORITY_LOW = "LOW"

MIN_CPU_FLOOR = 0.01                  # 10m
MIN_MEM_FLOOR = 32 * 1024 * 1024      # 32 MiB
DEFAULT_CPU_REQ = 0.1                 # 100m default for BestEffort pods
DEFAULT_MEM_REQ = 128 * 1024 * 1024   # 128 MiB default for BestEffort pods


def fmt_cpu(cores: float) -> str:
    if cores <= 0:
        return "0"
    if cores < 1:
        return f"{max(1, int(round(cores * 1000)))}m"
    return f"{cores:.2f}"


def fmt_mem(bytes_val: float) -> str:
    if bytes_val <= 0:
        return "0"
    if bytes_val >= 1024**3:
        return f"{bytes_val / 1024**3:.1f}Gi"
    if bytes_val >= 1024**2:
        return f"{max(1, int(round(bytes_val / 1024**2)))}Mi"
    if bytes_val >= 1024:
        return f"{max(1, int(round(bytes_val / 1024)))}Ki"
    return f"{bytes_val:.0f}"


def build_k8s_patch_yaml(
    kind: str,
    name: str,
    namespace: str,
    container_name: str,
    cpu_request: str,
    mem_request: str,
    cpu_limit: str = "",
    mem_limit: str = "",
    replicas: int = None,
) -> str:
    """Build a valid Kubernetes Strategic Merge Patch YAML snippet."""
    if kind == "Deployment" and replicas is not None:
        return (
            f"apiVersion: apps/v1\n"
            f"kind: Deployment\n"
            f"metadata:\n"
            f"  name: {name}\n"
            f"  namespace: {namespace}\n"
            f"spec:\n"
            f"  replicas: {replicas}"
        )

    lines = [
        "apiVersion: apps/v1",
        f"kind: {kind if kind in ('Deployment', 'StatefulSet', 'DaemonSet') else 'Deployment'}",
        "metadata:",
        f"  name: {name}",
        f"  namespace: {namespace}",
        "spec:",
        "  template:",
        "    spec:",
        "      containers:",
        f"        - name: {container_name}",
        "          resources:",
        "            requests:",
        f'              cpu: "{cpu_request}"',
        f'              memory: "{mem_request}"',
    ]
    if cpu_limit and mem_limit:
        lines.extend([
            "            limits:",
            f'              cpu: "{cpu_limit}"',
            f'              memory: "{mem_limit}"',
        ])
    return "\n".join(lines)


class RecommendationEngine:
    """Generates prioritized FinOps & reliability recommendations from cluster analysis."""

    def __init__(
        self,
        analysis: Dict[str, Any],
        provider: str = "GCP",
        headroom_pct: float = 0.30,
    ):
        self.analysis = analysis
        self.provider = provider
        self.headroom_pct = max(0.10, min(headroom_pct, 1.00))
        self.calculator = CostCalculator(provider=provider)

    def generate(self) -> List[Dict[str, Any]]:
        broken_deployment_keys = {
            f"{d['namespace']}/{d['name']}"
            for d in self.analysis.get("deployments", [])
            if "all_replicas_down" in d.get("issues", []) or "idle_deployment" in d.get("issues", [])
        }

        recs: List[Dict[str, Any]] = []
        recs.extend(self._deployment_recommendations())
        recs.extend(self._pod_recommendations(broken_deployment_keys))
        recs.extend(self._namespace_recommendations())

        priority_order = {PRIORITY_HIGH: 0, PRIORITY_MEDIUM: 1, PRIORITY_LOW: 2}
        recs.sort(key=lambda r: (
            priority_order.get(r["priority"], 3),
            -r.get("estimated_monthly_saving_usd", 0.0),
        ))
        return recs

    def _pod_recommendations(self, broken_deployment_keys: set) -> List[Dict[str, Any]]:
        recs = []
        headroom = 1.0 + self.headroom_pct

        for pod in self.analysis.get("pods", []):
            issues = pod.get("issues", [])
            owner_key = f"{pod['namespace']}/{pod.get('owner_name', '')}"

            # Skip pods belonging to a broken/idle deployment already scaled to 0 at deployment level
            if owner_key in broken_deployment_keys and (
                pod.get("status") == "Pending" or "idle_cpu" in issues or "idle_memory" in issues
            ):
                continue

            workload_name = pod.get("owner_name") or pod["name"]
            workload_kind = pod.get("owner_kind") or "Deployment"
            first_container = (pod.get("containers") or [{}])[0].get("name", workload_name)

            # 1. Reliability risks (OOM / CPU throttling)
            if "oom_risk" in issues or "throttling_risk" in issues:
                rec_cpu = max(pod["cpu_p95"] * headroom, pod["cpu_request"] * 1.25, MIN_CPU_FLOOR)
                rec_mem = max(pod["memory_p95"] * headroom, pod["memory_request"] * 1.25, MIN_MEM_FLOOR)
                rec_cpu_str = fmt_cpu(rec_cpu)
                rec_mem_str = fmt_mem(rec_mem)
                recs.append({
                    "type": "INCREASE_RESOURCE_HEADROOM",
                    "priority": PRIORITY_HIGH,
                    "target": pod["name"],
                    "workload_name": workload_name,
                    "namespace": pod["namespace"],
                    "description": (
                        f"Pod '{pod['name']}' is near saturation (CPU {pod['cpu_util_pct']}%, "
                        f"P95 {pod['cpu_p95_pct']}%; Mem {pod['memory_util_pct']}%, P95 {pod['memory_p95_pct']}%). "
                        f"High risk of CPU throttling or OOMKilled."
                    ),
                    "action": f"Increase requests/limits to P95 + {int(self.headroom_pct * 100)}% safety headroom",
                    "current_cpu_request": fmt_cpu(pod["cpu_request"]),
                    "recommended_cpu_request": rec_cpu_str,
                    "current_mem_request": fmt_mem(pod["memory_request"]),
                    "recommended_mem_request": rec_mem_str,
                    "cpu_saving_cores": 0.0,
                    "mem_saving_bytes": 0.0,
                    "estimated_monthly_saving_usd": 0.0,
                    "yaml_patch": build_k8s_patch_yaml(
                        workload_kind, workload_name, pod["namespace"], first_container,
                        rec_cpu_str, rec_mem_str,
                        fmt_cpu(rec_cpu * 1.5), fmt_mem(rec_mem * 1.5),
                    ),
                })
                continue

            # 2. Missing requests (BestEffort QoS risk)
            if "missing_requests" in issues:
                rec_cpu = max(pod["cpu_p95"] * headroom, DEFAULT_CPU_REQ)
                rec_mem = max(pod["memory_p95"] * headroom, DEFAULT_MEM_REQ)
                rec_cpu_str = fmt_cpu(rec_cpu)
                rec_mem_str = fmt_mem(rec_mem)
                recs.append({
                    "type": "SET_RESOURCE_REQUESTS",
                    "priority": PRIORITY_MEDIUM,
                    "target": pod["name"],
                    "workload_name": workload_name,
                    "namespace": pod["namespace"],
                    "description": (
                        f"Pod '{pod['name']}' has BestEffort QoS (missing CPU/memory requests). "
                        f"Observed usage: CPU {fmt_cpu(pod['cpu_actual'])}, Mem {fmt_mem(pod['memory_actual'])}."
                    ),
                    "action": "Define explicit resource requests and limits to prevent noisy-neighbor eviction",
                    "current_cpu_request": fmt_cpu(pod["cpu_request"]),
                    "recommended_cpu_request": rec_cpu_str,
                    "current_mem_request": fmt_mem(pod["memory_request"]),
                    "recommended_mem_request": rec_mem_str,
                    "cpu_saving_cores": 0.0,
                    "mem_saving_bytes": 0.0,
                    "estimated_monthly_saving_usd": 0.0,
                    "yaml_patch": build_k8s_patch_yaml(
                        workload_kind, workload_name, pod["namespace"], first_container,
                        rec_cpu_str, rec_mem_str,
                        fmt_cpu(rec_cpu * 2.0), fmt_mem(rec_mem * 1.5),
                    ),
                })
                continue

            # 3. Idle pods (<10m CPU or <30MiB Mem)
            if "idle_cpu" in issues or "idle_memory" in issues:
                rec_cpu_str = fmt_cpu(max(pod["cpu_p95"] * headroom, MIN_CPU_FLOOR))
                rec_mem_str = fmt_mem(max(pod["memory_p95"] * headroom, MIN_MEM_FLOOR))
                cpu_save = pod["cpu_wasted"]
                mem_save = pod["memory_wasted"]
                recs.append({
                    "type": "REMOVE_IDLE_POD",
                    "priority": PRIORITY_HIGH,
                    "target": pod["name"],
                    "workload_name": workload_name,
                    "namespace": pod["namespace"],
                    "description": (
                        f"Pod '{pod['name']}' in '{pod['namespace']}' is nearly idle "
                        f"(CPU: {fmt_cpu(pod['cpu_actual'])}, Mem: {fmt_mem(pod['memory_actual'])}). "
                        f"Scale down to 0 or decommission."
                    ),
                    "action": "Scale workload to 0 replicas or delete unused deployment",
                    "current_cpu_request": fmt_cpu(pod["cpu_request"]),
                    "recommended_cpu_request": rec_cpu_str,
                    "current_mem_request": fmt_mem(pod["memory_request"]),
                    "recommended_mem_request": rec_mem_str,
                    "cpu_saving_cores": round(cpu_save, 4),
                    "mem_saving_bytes": round(mem_save, 0),
                    "estimated_monthly_saving_usd": self._estimate_saving(cpu_save, mem_save),
                    "yaml_patch": build_k8s_patch_yaml(
                        "Deployment", workload_name, pod["namespace"], first_container,
                        rec_cpu_str, rec_mem_str, replicas=0,
                    ),
                })
                continue

            # 4. Severely over-provisioned (<10% utilization)
            if "overprovisioned_cpu" in issues or "overprovisioned_memory" in issues:
                new_cpu = max(pod["cpu_p95"] * headroom, MIN_CPU_FLOOR)
                new_mem = max(pod["memory_p95"] * headroom, MIN_MEM_FLOOR)
                cpu_save = max(0.0, pod["cpu_request"] - new_cpu)
                mem_save = max(0.0, pod["memory_request"] - new_mem)
                rec_cpu_str = fmt_cpu(new_cpu)
                rec_mem_str = fmt_mem(new_mem)
                recs.append({
                    "type": "REDUCE_OVERPROVISIONED_RESOURCES",
                    "priority": PRIORITY_HIGH,
                    "target": pod["name"],
                    "workload_name": workload_name,
                    "namespace": pod["namespace"],
                    "description": (
                        f"Pod '{pod['name']}' is severely over-provisioned "
                        f"(CPU util {pod['cpu_util_pct']}%, Mem util {pod['memory_util_pct']}%). "
                        f"P95 peak: {fmt_cpu(pod['cpu_p95'])} CPU / {fmt_mem(pod['memory_p95'])} Mem."
                    ),
                    "action": f"Right-size requests to P95 + {int(self.headroom_pct * 100)}% headroom",
                    "current_cpu_request": fmt_cpu(pod["cpu_request"]),
                    "recommended_cpu_request": rec_cpu_str,
                    "current_mem_request": fmt_mem(pod["memory_request"]),
                    "recommended_mem_request": rec_mem_str,
                    "cpu_saving_cores": round(cpu_save, 4),
                    "mem_saving_bytes": round(mem_save, 0),
                    "estimated_monthly_saving_usd": self._estimate_saving(cpu_save, mem_save),
                    "yaml_patch": build_k8s_patch_yaml(
                        workload_kind, workload_name, pod["namespace"], first_container,
                        rec_cpu_str, rec_mem_str,
                        fmt_cpu(new_cpu * 2.0), fmt_mem(new_mem * 1.5),
                    ),
                })
                continue

            # 5. Moderately underutilized (<25% utilization)
            if "underutilized_cpu" in issues or "underutilized_memory" in issues:
                new_cpu = max(pod["cpu_p95"] * headroom, MIN_CPU_FLOOR)
                new_mem = max(pod["memory_p95"] * headroom, MIN_MEM_FLOOR)
                cpu_save = max(0.0, pod["cpu_request"] - new_cpu)
                mem_save = max(0.0, pod["memory_request"] - new_mem)
                if cpu_save <= 0 and mem_save <= 0:
                    continue
                rec_cpu_str = fmt_cpu(new_cpu)
                rec_mem_str = fmt_mem(new_mem)
                recs.append({
                    "type": "RIGHTSIZE_WORKLOAD",
                    "priority": PRIORITY_MEDIUM,
                    "target": pod["name"],
                    "workload_name": workload_name,
                    "namespace": pod["namespace"],
                    "description": (
                        f"Pod '{pod['name']}' is underutilized "
                        f"(CPU util {pod['cpu_util_pct']}%, Mem util {pod['memory_util_pct']}%)."
                    ),
                    "action": f"Right-size requests to P95 + {int(self.headroom_pct * 100)}% headroom",
                    "current_cpu_request": fmt_cpu(pod["cpu_request"]),
                    "recommended_cpu_request": rec_cpu_str,
                    "current_mem_request": fmt_mem(pod["memory_request"]),
                    "recommended_mem_request": rec_mem_str,
                    "cpu_saving_cores": round(cpu_save, 4),
                    "mem_saving_bytes": round(mem_save, 0),
                    "estimated_monthly_saving_usd": self._estimate_saving(cpu_save, mem_save),
                    "yaml_patch": build_k8s_patch_yaml(
                        workload_kind, workload_name, pod["namespace"], first_container,
                        rec_cpu_str, rec_mem_str,
                        fmt_cpu(new_cpu * 2.0), fmt_mem(new_mem * 1.5),
                    ),
                })

        return recs

    def _deployment_recommendations(self) -> List[Dict[str, Any]]:
        recs = []
        for dep in self.analysis.get("deployments", []):
            issues = dep.get("issues", [])
            if "idle_deployment" in issues or "all_replicas_down" in issues:
                replicas = dep.get("replicas", 0)
                cpu_save = dep.get("per_replica_cpu_request", 0.0) * replicas
                mem_save = dep.get("per_replica_mem_request", 0.0) * replicas
                recs.append({
                    "type": "SCALE_DOWN_DEPLOYMENT",
                    "priority": PRIORITY_HIGH,
                    "target": dep["name"],
                    "workload_name": dep["name"],
                    "namespace": dep["namespace"],
                    "description": (
                        f"Deployment '{dep['name']}' has {replicas} desired replicas with "
                        f"{dep['ready_replicas']} ready. Reclaim reserved capacity or debug CrashLoop/Pending pods."
                    ),
                    "action": "Scale deployment to 0 replicas until root cause is resolved",
                    "current_replicas": replicas,
                    "recommended_replicas": 0,
                    "current_cpu_request": fmt_cpu(cpu_save) if cpu_save > 0 else "N/A",
                    "recommended_cpu_request": "0",
                    "current_mem_request": fmt_mem(mem_save) if mem_save > 0 else "N/A",
                    "recommended_mem_request": "0",
                    "cpu_saving_cores": round(cpu_save, 4),
                    "mem_saving_bytes": round(mem_save, 0),
                    "estimated_monthly_saving_usd": self._estimate_saving(cpu_save, mem_save),
                    "yaml_patch": build_k8s_patch_yaml(
                        "Deployment", dep["name"], dep["namespace"], dep["name"],
                        "0", "0", replicas=0,
                    ),
                })
        return recs

    def _namespace_recommendations(self) -> List[Dict[str, Any]]:
        """Advisory namespace consolidation insights (0 direct savings to avoid double counting)."""
        recs = []
        for ns in self.analysis.get("namespaces", []):
            if ns["cpu_used"] < 0.10 and ns["name"] not in ("kube-system", "monitoring"):
                recs.append({
                    "type": "REVIEW_IDLE_NAMESPACE",
                    "priority": PRIORITY_LOW,
                    "target": ns["name"],
                    "workload_name": ns["name"],
                    "namespace": ns["name"],
                    "description": (
                        f"Namespace '{ns['name']}' consumes only {fmt_cpu(ns['cpu_used'])} CPU "
                        f"against {fmt_cpu(ns.get('cpu_requested', 0))} requested. "
                        f"Consider enforcing a ResourceQuota / LimitRange or consolidating environments."
                    ),
                    "action": "Apply namespace LimitRange / ResourceQuota or consolidate idle environment",
                    "current_cpu_request": fmt_cpu(ns.get("cpu_requested", ns["cpu_used"])),
                    "recommended_cpu_request": fmt_cpu(ns["cpu_used"] * 1.5),
                    "current_mem_request": fmt_mem(ns.get("memory_requested", ns["memory_used"])),
                    "recommended_mem_request": fmt_mem(ns["memory_used"] * 1.5),
                    "cpu_saving_cores": 0.0,
                    "mem_saving_bytes": 0.0,
                    "estimated_monthly_saving_usd": 0.0,
                    "yaml_patch": (
                        "apiVersion: v1\n"
                        "kind: ResourceQuota\n"
                        "metadata:\n"
                        f"  name: {ns['name']}-quota\n"
                        f"  namespace: {ns['name']}\n"
                        "spec:\n"
                        "  hard:\n"
                        f'    requests.cpu: "{fmt_cpu(max(ns["cpu_used"] * 2.0, 0.25))}"\n'
                        f'    requests.memory: "{fmt_mem(max(ns["memory_used"] * 2.0, 256 * 1024**2))}"'
                    ),
                })
        return recs

    def _estimate_saving(self, cpu_cores: float, mem_bytes: float) -> float:
        return round(self.calculator.monthly_saving(cpu_cores, mem_bytes), 2)
