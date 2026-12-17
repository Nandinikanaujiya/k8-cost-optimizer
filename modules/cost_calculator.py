"""
Cost Calculator
Estimates cloud infrastructure spend and savings across GCP, AWS, and Azure.
"""

from typing import Any, Dict, List

HOURS_PER_MONTH = 730.0

# On-demand compute + memory unit pricing (USD per hour)
PROVIDERS = {
    "GCP": {
        "cpu_per_core_hour": 0.031611,
        "mem_per_gib_hour": 0.004237,
        "reference_instance": "n2-standard (us-central1)",
    },
    "AWS": {
        "cpu_per_core_hour": 0.034000,
        "mem_per_gib_hour": 0.004500,
        "reference_instance": "c5 / m5 (us-east-1)",
    },
    "Azure": {
        "cpu_per_core_hour": 0.033000,
        "mem_per_gib_hour": 0.004400,
        "reference_instance": "Dv3 / Dsv3 (eastus)",
    },
}


class CostCalculator:
    """Computes current spend, potential monthly/annual savings, and multi-cloud breakdowns."""

    def __init__(self, provider: str = "GCP"):
        self.provider = provider if provider in PROVIDERS else "GCP"
        cfg = PROVIDERS[self.provider]
        self.cpu_price = cfg["cpu_per_core_hour"]
        self.mem_price = cfg["mem_per_gib_hour"]
        self.reference_instance = cfg["reference_instance"]

    def monthly_cost(self, cpu_cores: float, mem_bytes: float) -> float:
        return self._cost_for_rates(cpu_cores, mem_bytes, self.cpu_price, self.mem_price)

    def monthly_saving(self, cpu_cores_saved: float, mem_bytes_saved: float) -> float:
        return self.monthly_cost(cpu_cores_saved, mem_bytes_saved)

    @staticmethod
    def _cost_for_rates(cpu_cores: float, mem_bytes: float, cpu_rate: float, mem_rate: float) -> float:
        mem_gib = mem_bytes / (1024**3)
        return (cpu_cores * cpu_rate + mem_gib * mem_rate) * HOURS_PER_MONTH

    def calculate_from_recommendations(
        self,
        recommendations: List[Dict[str, Any]],
        cluster_summary: Dict[str, Any] = None,
    ) -> Dict[str, Any]:
        total_cpu_saved = sum(r.get("cpu_saving_cores", 0.0) for r in recommendations)
        total_mem_saved = sum(r.get("mem_saving_bytes", 0.0) for r in recommendations)
        total_monthly = round(self.monthly_saving(total_cpu_saved, total_mem_saved), 2)

        # Current cluster monthly spend from requested resources (if provided)
        cluster_summary = cluster_summary or {}
        req_cpu = cluster_summary.get("total_cpu_requested", 0.0)
        req_mem = cluster_summary.get("total_mem_requested", 0.0)
        current_monthly_cost = round(self.monthly_cost(req_cpu, req_mem), 2)
        optimized_monthly_cost = round(max(0.0, current_monthly_cost - total_monthly), 2)
        savings_pct = (
            round(min(100.0, (total_monthly / current_monthly_cost) * 100.0), 1)
            if current_monthly_cost > 0 else 0.0
        )

        breakdown_by_provider = {
            pname: round(
                self._cost_for_rates(
                    total_cpu_saved,
                    total_mem_saved,
                    cfg["cpu_per_core_hour"],
                    cfg["mem_per_gib_hour"],
                ),
                2,
            )
            for pname, cfg in PROVIDERS.items()
        }

        breakdown_by_type: Dict[str, float] = {}
        breakdown_by_namespace: Dict[str, float] = {}
        for rec in recommendations:
            saving = rec.get("estimated_monthly_saving_usd", 0.0)
            rtype = rec.get("type", "OTHER")
            ns = rec.get("namespace", "unknown")
            breakdown_by_type[rtype] = breakdown_by_type.get(rtype, 0.0) + saving
            breakdown_by_namespace[ns] = breakdown_by_namespace.get(ns, 0.0) + saving

        return {
            "total_cpu_cores_saved": round(total_cpu_saved, 4),
            "total_memory_gib_saved": round(total_mem_saved / (1024**3), 3),
            "current_monthly_cost_usd": current_monthly_cost,
            "optimized_monthly_cost_usd": optimized_monthly_cost,
            "savings_pct": savings_pct,
            "total_monthly_saving_usd": total_monthly,
            "total_annual_saving_usd": round(total_monthly * 12, 2),
            "by_provider": breakdown_by_provider,
            "by_recommendation_type": {k: round(v, 2) for k, v in breakdown_by_type.items()},
            "by_namespace": {k: round(v, 2) for k, v in breakdown_by_namespace.items()},
            "pricing_assumptions": {
                "provider": self.provider,
                "reference_instance": self.reference_instance,
                "cpu_per_core_hour_usd": self.cpu_price,
                "mem_per_gib_hour_usd": self.mem_price,
                "hours_per_month": HOURS_PER_MONTH,
            },
        }
