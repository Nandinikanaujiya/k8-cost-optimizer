"""
Recommendation Engine
Generates actionable optimization recommendations from analysis results.
"""

from typing import List, Dict, Any


PRIORITY_HIGH = "HIGH"
PRIORITY_MEDIUM = "MEDIUM"
PRIORITY_LOW = "LOW"


def fmt_cpu(cores: float) -> str:
    if cores < 1:
        return f"{int(cores * 1000)}m"
    return f"{cores:.2f}"


def fmt_mem(bytes_val: float) -> str:
    if bytes_val >= 1024 ** 3:
        return f"{bytes_val / 1024**3:.1f}Gi"
    if bytes_val >= 1024 ** 2:
        return f"{bytes_val / 1024**2:.0f}Mi"
    if bytes_val >= 1024:
        return f"{bytes_val / 1024:.0f}Ki"
    return f"{bytes_val:.0f}B"


class RecommendationEngine:
    def __init__(self, analysis: Dict[str, Any], provider: str = "GCP"):
        self.analysis = analysis
        self.provider = provider

    def generate(self) -> List[Dict]:
        recs = []
        recs.extend(self._pod_recommendations())
        recs.extend(self._deployment_recommendations())
        recs.extend(self._namespace_recommendations())
        # Sort: HIGH first, then by estimated_saving desc
        priority_order = {PRIORITY_HIGH: 0, PRIORITY_MEDIUM: 1, PRIORITY_LOW: 2}
        recs.sort(key=lambda r: (priority_order[r["priority"]], -r.get("estimated_monthly_saving_usd", 0)))
        return recs

    def _pod_recommendations(self) -> List[Dict]:
        recs = []
        for pod in self.analysis.get("pods", []):
            issues = pod.get("issues", [])

            if "idle_cpu" in issues or "idle_memory" in issues:
                recs.append({
                    "type": "REMOVE_IDLE_POD",
                    "priority": PRIORITY_HIGH,
                    "target": pod["name"],
                    "namespace": pod["namespace"],
                    "description": f"Pod '{pod['name']}' in namespace '{pod['namespace']}' is nearly idle "
                                   f"(CPU: {fmt_cpu(pod['cpu_actual'])}, Mem: {fmt_mem(pod['memory_actual'])}). "
                                   f"Consider removing or scaling down this workload.",
                    "action": "Scale to 0 replicas or delete the pod/deployment",
                    "current_cpu_request": fmt_cpu(pod["cpu_request"]),
                    "recommended_cpu_request": fmt_cpu(max(pod["cpu_actual"] * 1.3, 0.01)),
                    "current_mem_request": fmt_mem(pod["memory_request"]),
                    "recommended_mem_request": fmt_mem(max(pod["memory_actual"] * 1.3, 16 * 1024 * 1024)),
                    "cpu_saving_cores": round(pod["cpu_wasted"], 4),
                    "mem_saving_bytes": round(pod["memory_wasted"], 0),
                    "estimated_monthly_saving_usd": self._estimate_saving(pod["cpu_wasted"], pod["memory_wasted"]),
                })
                continue

            if "overprovisioned_cpu" in issues or "overprovisioned_memory" in issues:
                new_cpu = pod["cpu_actual"] * 1.5 if pod["cpu_actual"] > 0 else pod["cpu_request"] * 0.3
                new_mem = pod["memory_actual"] * 1.5 if pod["memory_actual"] > 0 else pod["memory_request"] * 0.3
                cpu_save = pod["cpu_request"] - new_cpu
                mem_save = pod["memory_request"] - new_mem
                recs.append({
                    "type": "REDUCE_OVERPROVISIONED_RESOURCES",
                    "priority": PRIORITY_HIGH,
                    "target": pod["name"],
                    "namespace": pod["namespace"],
                    "description": f"Pod '{pod['name']}' is severely over-provisioned. "
                                   f"CPU utilization: {pod['cpu_util_pct']}%, Memory utilization: {pod['memory_util_pct']}%.",
                    "action": "Reduce CPU and Memory requests to match actual usage + 50% headroom",
                    "current_cpu_request": fmt_cpu(pod["cpu_request"]),
                    "recommended_cpu_request": fmt_cpu(max(new_cpu, 0.01)),
                    "current_mem_request": fmt_mem(pod["memory_request"]),
                    "recommended_mem_request": fmt_mem(max(new_mem, 16 * 1024 * 1024)),
                    "cpu_saving_cores": round(max(cpu_save, 0), 4),
                    "mem_saving_bytes": round(max(mem_save, 0), 0),
                    "estimated_monthly_saving_usd": self._estimate_saving(max(cpu_save, 0), max(mem_save, 0)),
                })
                continue

            if "underutilized_cpu" in issues or "underutilized_memory" in issues:
                new_cpu = pod["cpu_actual"] * 1.5 if pod["cpu_actual"] > 0 else pod["cpu_request"] * 0.5
                new_mem = pod["memory_actual"] * 1.5 if pod["memory_actual"] > 0 else pod["memory_request"] * 0.5
                cpu_save = pod["cpu_request"] - new_cpu
                mem_save = pod["memory_request"] - new_mem
                recs.append({
                    "type": "REDUCE_CPU_REQUEST",
                    "priority": PRIORITY_MEDIUM,
                    "target": pod["name"],
                    "namespace": pod["namespace"],
                    "description": f"Pod '{pod['name']}' is underutilized. "
                                   f"CPU utilization: {pod['cpu_util_pct']}%, Memory utilization: {pod['memory_util_pct']}%.",
                    "action": "Reduce CPU and Memory requests to match actual usage + 50% headroom",
                    "current_cpu_request": fmt_cpu(pod["cpu_request"]),
                    "recommended_cpu_request": fmt_cpu(max(new_cpu, 0.01)),
                    "current_mem_request": fmt_mem(pod["memory_request"]),
                    "recommended_mem_request": fmt_mem(max(new_mem, 16 * 1024 * 1024)),
                    "cpu_saving_cores": round(max(cpu_save, 0), 4),
                    "mem_saving_bytes": round(max(mem_save, 0), 0),
                    "estimated_monthly_saving_usd": self._estimate_saving(max(cpu_save, 0), max(mem_save, 0)),
                })

        return recs

    def _deployment_recommendations(self) -> List[Dict]:
        recs = []
        for dep in self.analysis.get("deployments", []):
            issues = dep.get("issues", [])
            if "idle_deployment" in issues or "all_replicas_down" in issues:
                recs.append({
                    "type": "SCALE_DOWN_DEPLOYMENT",
                    "priority": PRIORITY_HIGH,
                    "target": dep["name"],
                    "namespace": dep["namespace"],
                    "description": f"Deployment '{dep['name']}' has {dep['replicas']} replicas but {dep['ready_replicas']} are ready. "
                                   f"This looks like an idle/broken workload.",
                    "action": f"Scale down to 0 or investigate why replicas are not ready",
                    "current_replicas": dep["replicas"],
                    "recommended_replicas": 0,
                    "current_cpu_request": "N/A",
                    "recommended_cpu_request": "N/A",
                    "current_mem_request": "N/A",
                    "recommended_mem_request": "N/A",
                    "cpu_saving_cores": 0,
                    "mem_saving_bytes": 0,
                    "estimated_monthly_saving_usd": 15.0,
                })
        return recs

    def _namespace_recommendations(self) -> List[Dict]:
        recs = []
        ns_data = self.analysis.get("namespaces", [])
        for ns in ns_data:
            if ns["cpu_used"] < 0.05 and ns["name"] not in ("kube-system", "monitoring"):
                recs.append({
                    "type": "REVIEW_IDLE_NAMESPACE",
                    "priority": PRIORITY_LOW,
                    "target": ns["name"],
                    "namespace": ns["name"],
                    "description": f"Namespace '{ns['name']}' has very low CPU usage ({fmt_cpu(ns['cpu_used'])}). "
                                   f"Consider consolidating or removing unused namespaces.",
                    "action": "Review workloads in this namespace and consolidate if possible",
                    "current_cpu_request": fmt_cpu(ns["cpu_used"]),
                    "recommended_cpu_request": "0 (remove)",
                    "current_mem_request": fmt_mem(ns["memory_used"]),
                    "recommended_mem_request": "0 (remove)",
                    "cpu_saving_cores": round(ns["cpu_used"], 4),
                    "mem_saving_bytes": round(ns["memory_used"], 0),
                    "estimated_monthly_saving_usd": self._estimate_saving(ns["cpu_used"], ns["memory_used"]),
                })
        return recs

    def _estimate_saving(self, cpu_cores: float, mem_bytes: float) -> float:
        """Rough monthly saving based on provider pricing."""
        from modules.cost_calculator import CostCalculator
        calc = CostCalculator(provider=self.provider)
        return round(calc.monthly_saving(cpu_cores, mem_bytes), 2)
