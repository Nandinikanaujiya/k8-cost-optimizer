"""
Cost Calculator
Estimates cloud cost savings based on reduced resource allocations.
Cloud pricing assumptions (GCP us-central1 on-demand, 2024):
  CPU  : $0.031611 per vCPU-hour
  Mem  : $0.004237 per GiB-hour
"""

from typing import Dict, Any, List

# GCP n2-standard pricing (per hour)
CPU_PRICE_PER_CORE_HOUR = 0.031611   # USD
MEM_PRICE_PER_GIB_HOUR  = 0.004237   # USD
HOURS_PER_MONTH         = 730.0

# AWS c5.xlarge equivalent
AWS_CPU_PRICE  = 0.034
AWS_MEM_PRICE  = 0.0045

# Azure D-series
AZURE_CPU_PRICE = 0.033
AZURE_MEM_PRICE = 0.0044

PROVIDERS = {
    "GCP":   (CPU_PRICE_PER_CORE_HOUR, MEM_PRICE_PER_GIB_HOUR),
    "AWS":   (AWS_CPU_PRICE,  AWS_MEM_PRICE),
    "Azure": (AZURE_CPU_PRICE, AZURE_MEM_PRICE),
}


class CostCalculator:
    def __init__(self, provider: str = "GCP"):
        self.provider = provider
        self.cpu_price, self.mem_price = PROVIDERS.get(provider, PROVIDERS["GCP"])

    def monthly_saving(self, cpu_cores_saved: float, mem_bytes_saved: float) -> float:
        mem_gib = mem_bytes_saved / (1024 ** 3)
        cpu_cost = cpu_cores_saved * self.cpu_price * HOURS_PER_MONTH
        mem_cost = mem_gib * self.mem_price * HOURS_PER_MONTH
        return cpu_cost + mem_cost

    def calculate_from_recommendations(self, recommendations: List[Dict]) -> Dict[str, Any]:
        total_cpu_saved = sum(r.get("cpu_saving_cores", 0) for r in recommendations)
        total_mem_saved = sum(r.get("mem_saving_bytes", 0) for r in recommendations)
        total_monthly   = sum(r.get("estimated_monthly_saving_usd", 0) for r in recommendations)

        breakdown_by_provider = {}
        for pname, (cpu_p, mem_p) in PROVIDERS.items():
            mem_gib = total_mem_saved / (1024 ** 3)
            monthly = (total_cpu_saved * cpu_p + mem_gib * mem_p) * HOURS_PER_MONTH
            breakdown_by_provider[pname] = round(monthly, 2)

        breakdown_by_type = {}
        for r in recommendations:
            rtype = r.get("type", "OTHER")
            breakdown_by_type[rtype] = breakdown_by_type.get(rtype, 0) + r.get("estimated_monthly_saving_usd", 0)
        breakdown_by_type = {k: round(v, 2) for k, v in breakdown_by_type.items()}

        breakdown_by_namespace = {}
        for r in recommendations:
            ns = r.get("namespace", "unknown")
            breakdown_by_namespace[ns] = breakdown_by_namespace.get(ns, 0) + r.get("estimated_monthly_saving_usd", 0)
        breakdown_by_namespace = {k: round(v, 2) for k, v in breakdown_by_namespace.items()}

        return {
            "total_cpu_cores_saved": round(total_cpu_saved, 4),
            "total_memory_gib_saved": round(total_mem_saved / (1024**3), 3),
            "total_monthly_saving_usd": round(total_monthly, 2),
            "total_annual_saving_usd": round(total_monthly * 12, 2),
            "by_provider": breakdown_by_provider,
            "by_recommendation_type": breakdown_by_type,
            "by_namespace": breakdown_by_namespace,
            "pricing_assumptions": {
                "provider": self.provider,
                "cpu_per_core_hour_usd": self.cpu_price,
                "mem_per_gib_hour_usd": self.mem_price,
                "hours_per_month": HOURS_PER_MONTH,
            },
        }
