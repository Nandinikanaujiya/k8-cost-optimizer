"""
Kubernetes Client Module
Connects to Kubernetes cluster and retrieves resource information.
"""

import logging
from typing import Dict, List, Optional

from kubernetes import client, config
from kubernetes.client.rest import ApiException

logger = logging.getLogger(__name__)


class KubernetesClient:
    """Wrapper around the Kubernetes Python client with deterministic demo fallback."""

    def __init__(
        self,
        kubeconfig_path: Optional[str] = None,
        in_cluster: bool = False,
        demo_mode: bool = False,
    ):
        self.kubeconfig_path = kubeconfig_path
        self.in_cluster = in_cluster
        self.demo_mode = demo_mode
        self.core_v1 = None
        self.apps_v1 = None
        self.connected = False
        if not self.demo_mode:
            self._connect()

    def _connect(self) -> None:
        try:
            if self.in_cluster:
                config.load_incluster_config()
                logger.info("Loaded in-cluster Kubernetes config")
            elif self.kubeconfig_path:
                config.load_kube_config(config_file=self.kubeconfig_path)
                logger.info("Loaded kubeconfig from %s", self.kubeconfig_path)
            else:
                config.load_kube_config()
                logger.info("Loaded default kubeconfig")

            self.core_v1 = client.CoreV1Api()
            self.apps_v1 = client.AppsV1Api()
            self.connected = True
        except Exception as exc:
            logger.warning("Could not connect to Kubernetes cluster (%s). Using demo data.", exc)
            self.connected = False

    def get_namespaces(self) -> List[str]:
        if not self.connected:
            return self._mock_namespaces()
        try:
            ns_list = self.core_v1.list_namespace()
            return [ns.metadata.name for ns in ns_list.items]
        except ApiException as exc:
            logger.error("Error fetching namespaces: %s", exc)
            return self._mock_namespaces()

    def get_pods(self, namespace: Optional[str] = None) -> List[Dict]:
        if not self.connected:
            pods = self._mock_pods()
            return [p for p in pods if p["namespace"] == namespace] if namespace else pods
        try:
            if namespace:
                pods = self.core_v1.list_namespaced_pod(namespace=namespace)
            else:
                pods = self.core_v1.list_pod_for_all_namespaces()
            result = []
            for pod in pods.items:
                containers = []
                for container in pod.spec.containers or []:
                    resources = container.resources
                    req = (resources.requests or {}) if resources and resources.requests else {}
                    lim = (resources.limits or {}) if resources and resources.limits else {}
                    containers.append({
                        "name": container.name,
                        "cpu_request": req.get("cpu", "0"),
                        "memory_request": req.get("memory", "0"),
                        "cpu_limit": lim.get("cpu", "0"),
                        "memory_limit": lim.get("memory", "0"),
                    })

                owners = pod.metadata.owner_references or []
                owner_kind = owners[0].kind if owners else "Pod"
                owner_name = owners[0].name if owners else pod.metadata.name

                result.append({
                    "name": pod.metadata.name,
                    "namespace": pod.metadata.namespace,
                    "status": pod.status.phase or "Unknown",
                    "qos_class": getattr(pod.status, "qos_class", None) or "BestEffort",
                    "node": pod.spec.node_name or "",
                    "owner_kind": owner_kind,
                    "owner_name": owner_name,
                    "containers": containers,
                })
            return result
        except ApiException as exc:
            logger.error("Error fetching pods: %s", exc)
            return self._mock_pods()

    def get_deployments(self, namespace: Optional[str] = None) -> List[Dict]:
        if not self.connected:
            deps = self._mock_deployments()
            return [d for d in deps if d["namespace"] == namespace] if namespace else deps
        try:
            if namespace:
                deps = self.apps_v1.list_namespaced_deployment(namespace=namespace)
            else:
                deps = self.apps_v1.list_deployment_for_all_namespaces()
            result = []
            for dep in deps.items:
                containers = (
                    dep.spec.template.spec.containers
                    if dep.spec and dep.spec.template and dep.spec.template.spec
                    else []
                ) or []
                cpu_reqs = []
                mem_reqs = []
                for container in containers:
                    res = container.resources
                    req = (res.requests or {}) if res and res.requests else {}
                    cpu_reqs.append(req.get("cpu", "0"))
                    mem_reqs.append(req.get("memory", "0"))
                result.append({
                    "name": dep.metadata.name,
                    "namespace": dep.metadata.namespace,
                    "replicas": dep.spec.replicas or 0,
                    "available_replicas": dep.status.available_replicas or 0,
                    "ready_replicas": dep.status.ready_replicas or 0,
                    "container_cpu_requests": cpu_reqs,
                    "container_memory_requests": mem_reqs,
                })
            return result
        except ApiException as exc:
            logger.error("Error fetching deployments: %s", exc)
            return self._mock_deployments()

    def get_nodes(self) -> List[Dict]:
        if not self.connected:
            return self._mock_nodes()
        try:
            nodes = self.core_v1.list_node()
            result = []
            for node in nodes.items:
                alloc = node.status.allocatable or {}
                cap = node.status.capacity or {}
                labels = node.metadata.labels or {}
                conditions = node.status.conditions or []
                is_ready = any(
                    c.type == "Ready" and c.status == "True" for c in conditions
                )
                instance_type = (
                    labels.get("node.kubernetes.io/instance-type")
                    or labels.get("beta.kubernetes.io/instance-type")
                    or "standard"
                )
                result.append({
                    "name": node.metadata.name,
                    "instance_type": instance_type,
                    "ready": is_ready,
                    "cpu_allocatable": alloc.get("cpu", "0"),
                    "memory_allocatable": alloc.get("memory", "0"),
                    "cpu_capacity": cap.get("cpu", "0"),
                    "memory_capacity": cap.get("memory", "0"),
                })
            return result
        except ApiException as exc:
            logger.error("Error fetching nodes: %s", exc)
            return self._mock_nodes()

    # ── Deterministic mock data for demo / offline mode ─────────────────────

    def _mock_namespaces(self) -> List[str]:
        return ["default", "kube-system", "monitoring", "production", "staging", "development"]

    def _mock_pods(self) -> List[Dict]:
        specs = [
            # Production: mix of healthy, multi-container, overprovisioned, high-load, idle
            ("production", "api-server-7d9f8b-x4k2p", "Running", "Burstable", "node-1", "Deployment", "api-server", [
                {"name": "api-server", "cpu_request": "500m", "memory_request": "512Mi", "cpu_limit": "1000m", "memory_limit": "1Gi"},
            ]),
            ("production", "payment-service-6c8b7d-m9p1q", "Running", "Guaranteed", "node-2", "Deployment", "payment-service", [
                {"name": "payment-service", "cpu_request": "500m", "memory_request": "512Mi", "cpu_limit": "500m", "memory_limit": "512Mi"},
            ]),
            ("production", "user-auth-5f4c9a-k2w8n", "Running", "Burstable", "node-1", "Deployment", "user-auth", [
                {"name": "user-auth", "cpu_request": "1000m", "memory_request": "1Gi", "cpu_limit": "2000m", "memory_limit": "2Gi"},
            ]),
            ("production", "notification-svc-8b7d6e-z3r7v", "Pending", "Burstable", "node-2", "Deployment", "notification-svc", [
                {"name": "notification-svc", "cpu_request": "250m", "memory_request": "512Mi", "cpu_limit": "500m", "memory_limit": "1Gi"},
            ]),
            ("production", "cache-redis-7a9c4b-p5n2j", "Running", "Burstable", "node-3", "StatefulSet", "cache-redis", [
                {"name": "redis", "cpu_request": "400m", "memory_request": "1Gi", "cpu_limit": "1000m", "memory_limit": "2Gi"},
                {"name": "redis-exporter", "cpu_request": "100m", "memory_request": "128Mi", "cpu_limit": "200m", "memory_limit": "256Mi"},
            ]),
            ("production", "checkout-worker-6d4e2a-t8m4r", "Running", "Burstable", "node-3", "Deployment", "checkout-worker", [
                {"name": "checkout-worker", "cpu_request": "250m", "memory_request": "256Mi", "cpu_limit": "300m", "memory_limit": "320Mi"},
            ]),
            # Staging
            ("staging", "api-server-staging-5b6d8c-q1l9x", "Running", "Burstable", "node-1", "Deployment", "api-server-staging", [
                {"name": "api-server-staging", "cpu_request": "500m", "memory_request": "1Gi", "cpu_limit": "1000m", "memory_limit": "2Gi"},
            ]),
            ("staging", "test-runner-9f2a1d-v4c6m", "Running", "Burstable", "node-2", "Deployment", "test-runner", [
                {"name": "test-runner", "cpu_request": "500m", "memory_request": "512Mi", "cpu_limit": "1000m", "memory_limit": "1Gi"},
            ]),
            ("staging", "mock-backend-4c7e3b-h7j5k", "Running", "Burstable", "node-2", "Deployment", "mock-backend", [
                {"name": "mock-backend", "cpu_request": "250m", "memory_request": "256Mi", "cpu_limit": "500m", "memory_limit": "512Mi"},
            ]),
            # Development
            ("development", "dev-api-8e1f5c-b3w9s", "Running", "Burstable", "node-1", "Deployment", "dev-api", [
                {"name": "dev-api", "cpu_request": "500m", "memory_request": "512Mi", "cpu_limit": "1000m", "memory_limit": "1Gi"},
            ]),
            ("development", "dev-frontend-6a4b9d-n6y2p", "Running", "Burstable", "node-1", "Deployment", "dev-frontend", [
                {"name": "dev-frontend", "cpu_request": "250m", "memory_request": "512Mi", "cpu_limit": "500m", "memory_limit": "1Gi"},
            ]),
            ("development", "legacy-worker-7c2d1f-r8q3z", "Running", "BestEffort", "node-2", "Deployment", "legacy-worker", [
                {"name": "legacy-worker", "cpu_request": "0", "memory_request": "0", "cpu_limit": "0", "memory_limit": "0"},
            ]),
            # Monitoring
            ("monitoring", "prometheus-7f8a9c-d2k5m", "Running", "Burstable", "node-3", "Deployment", "prometheus", [
                {"name": "prometheus", "cpu_request": "500m", "memory_request": "1Gi", "cpu_limit": "1000m", "memory_limit": "2Gi"},
            ]),
            ("monitoring", "grafana-5d3e7b-w9m1t", "Running", "Burstable", "node-3", "Deployment", "grafana", [
                {"name": "grafana", "cpu_request": "250m", "memory_request": "512Mi", "cpu_limit": "500m", "memory_limit": "1Gi"},
            ]),
            ("monitoring", "alertmanager-6b1c4a-x5v8n", "Running", "Burstable", "node-3", "Deployment", "alertmanager", [
                {"name": "alertmanager", "cpu_request": "100m", "memory_request": "256Mi", "cpu_limit": "200m", "memory_limit": "512Mi"},
            ]),
            # Default & kube-system
            ("default", "nginx-ingress-9c4d2e-l7p3q", "Running", "Burstable", "node-1", "Deployment", "nginx-ingress", [
                {"name": "nginx-ingress", "cpu_request": "500m", "memory_request": "512Mi", "cpu_limit": "1000m", "memory_limit": "1Gi"},
            ]),
            ("default", "cert-manager-4a8b6c-m2r9k", "Running", "Burstable", "node-2", "Deployment", "cert-manager", [
                {"name": "cert-manager", "cpu_request": "200m", "memory_request": "256Mi", "cpu_limit": "500m", "memory_limit": "512Mi"},
            ]),
            ("kube-system", "coredns-565d847f94-j4n8w", "Running", "Burstable", "node-1", "Deployment", "coredns", [
                {"name": "coredns", "cpu_request": "100m", "memory_request": "128Mi", "cpu_limit": "200m", "memory_limit": "256Mi"},
            ]),
            ("kube-system", "metrics-server-7b9c5d-f3t6x", "Running", "Burstable", "node-2", "Deployment", "metrics-server", [
                {"name": "metrics-server", "cpu_request": "100m", "memory_request": "200Mi", "cpu_limit": "250m", "memory_limit": "512Mi"},
            ]),
        ]
        return [
            {
                "name": name,
                "namespace": ns,
                "status": status,
                "qos_class": qos,
                "node": node,
                "owner_kind": okind,
                "owner_name": oname,
                "containers": containers,
            }
            for ns, name, status, qos, node, okind, oname, containers in specs
        ]

    def _mock_deployments(self) -> List[Dict]:
        return [
            {"name": "api-server", "namespace": "production", "replicas": 3, "available_replicas": 3, "ready_replicas": 3, "container_cpu_requests": ["500m"], "container_memory_requests": ["512Mi"]},
            {"name": "payment-service", "namespace": "production", "replicas": 2, "available_replicas": 2, "ready_replicas": 2, "container_cpu_requests": ["500m"], "container_memory_requests": ["512Mi"]},
            {"name": "user-auth", "namespace": "production", "replicas": 2, "available_replicas": 1, "ready_replicas": 1, "container_cpu_requests": ["1000m"], "container_memory_requests": ["1Gi"]},
            {"name": "notification-svc", "namespace": "production", "replicas": 2, "available_replicas": 0, "ready_replicas": 0, "container_cpu_requests": ["250m"], "container_memory_requests": ["512Mi"]},
            {"name": "checkout-worker", "namespace": "production", "replicas": 2, "available_replicas": 2, "ready_replicas": 2, "container_cpu_requests": ["250m"], "container_memory_requests": ["256Mi"]},
            {"name": "api-server-staging", "namespace": "staging", "replicas": 2, "available_replicas": 2, "ready_replicas": 2, "container_cpu_requests": ["500m"], "container_memory_requests": ["1Gi"]},
            {"name": "test-runner", "namespace": "staging", "replicas": 1, "available_replicas": 0, "ready_replicas": 0, "container_cpu_requests": ["500m"], "container_memory_requests": ["512Mi"]},
            {"name": "dev-api", "namespace": "development", "replicas": 1, "available_replicas": 1, "ready_replicas": 1, "container_cpu_requests": ["500m"], "container_memory_requests": ["512Mi"]},
            {"name": "prometheus", "namespace": "monitoring", "replicas": 1, "available_replicas": 1, "ready_replicas": 1, "container_cpu_requests": ["500m"], "container_memory_requests": ["1Gi"]},
            {"name": "grafana", "namespace": "monitoring", "replicas": 1, "available_replicas": 1, "ready_replicas": 1, "container_cpu_requests": ["250m"], "container_memory_requests": ["512Mi"]},
        ]

    def _mock_nodes(self) -> List[Dict]:
        return [
            {"name": "node-1", "instance_type": "n2-standard-4", "ready": True, "cpu_allocatable": "3920m", "memory_allocatable": "7600Mi", "cpu_capacity": "4", "memory_capacity": "8Gi"},
            {"name": "node-2", "instance_type": "n2-standard-4", "ready": True, "cpu_allocatable": "3920m", "memory_allocatable": "7600Mi", "cpu_capacity": "4", "memory_capacity": "8Gi"},
            {"name": "node-3", "instance_type": "n2-standard-8", "ready": True, "cpu_allocatable": "7840m", "memory_allocatable": "15360Mi", "cpu_capacity": "8", "memory_capacity": "16Gi"},
        ]
