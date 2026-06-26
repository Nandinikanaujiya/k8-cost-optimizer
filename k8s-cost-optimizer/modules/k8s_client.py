"""
Kubernetes Client Module
Connects to Kubernetes cluster and retrieves resource information.
"""

import logging
from typing import Optional
from kubernetes import client, config
from kubernetes.client.rest import ApiException

logger = logging.getLogger(__name__)


class KubernetesClient:
    def __init__(self, kubeconfig_path: Optional[str] = None, in_cluster: bool = False):
        self.kubeconfig_path = kubeconfig_path
        self.in_cluster = in_cluster
        self.core_v1 = None
        self.apps_v1 = None
        self.connected = False
        self._connect()

    def _connect(self):
        try:
            if self.in_cluster:
                config.load_incluster_config()
                logger.info("Loaded in-cluster Kubernetes config")
            elif self.kubeconfig_path:
                config.load_kube_config(config_file=self.kubeconfig_path)
                logger.info(f"Loaded kubeconfig from {self.kubeconfig_path}")
            else:
                config.load_kube_config()
                logger.info("Loaded default kubeconfig")

            self.core_v1 = client.CoreV1Api()
            self.apps_v1 = client.AppsV1Api()
            self.connected = True
        except Exception as e:
            logger.warning(f"Could not connect to Kubernetes cluster: {e}. Using mock data.")
            self.connected = False

    def get_namespaces(self) -> list:
        if not self.connected:
            return self._mock_namespaces()
        try:
            ns_list = self.core_v1.list_namespace()
            return [ns.metadata.name for ns in ns_list.items]
        except ApiException as e:
            logger.error(f"Error fetching namespaces: {e}")
            return self._mock_namespaces()

    def get_pods(self, namespace: str = None) -> list:
        if not self.connected:
            return self._mock_pods()
        try:
            if namespace:
                pods = self.core_v1.list_namespaced_pod(namespace=namespace)
            else:
                pods = self.core_v1.list_pod_for_all_namespaces()
            result = []
            for pod in pods.items:
                containers = []
                for c in pod.spec.containers:
                    resources = c.resources or {}
                    req = resources.requests or {} if hasattr(resources, 'requests') and resources.requests else {}
                    lim = resources.limits or {} if hasattr(resources, 'limits') and resources.limits else {}
                    containers.append({
                        "name": c.name,
                        "cpu_request": req.get("cpu", "0"),
                        "memory_request": req.get("memory", "0"),
                        "cpu_limit": lim.get("cpu", "0"),
                        "memory_limit": lim.get("memory", "0"),
                    })
                result.append({
                    "name": pod.metadata.name,
                    "namespace": pod.metadata.namespace,
                    "status": pod.status.phase,
                    "node": pod.spec.node_name,
                    "containers": containers,
                })
            return result
        except ApiException as e:
            logger.error(f"Error fetching pods: {e}")
            return self._mock_pods()

    def get_deployments(self, namespace: str = None) -> list:
        if not self.connected:
            return self._mock_deployments()
        try:
            if namespace:
                deps = self.apps_v1.list_namespaced_deployment(namespace=namespace)
            else:
                deps = self.apps_v1.list_deployment_for_all_namespaces()
            result = []
            for d in deps.items:
                result.append({
                    "name": d.metadata.name,
                    "namespace": d.metadata.namespace,
                    "replicas": d.spec.replicas or 0,
                    "available_replicas": d.status.available_replicas or 0,
                    "ready_replicas": d.status.ready_replicas or 0,
                })
            return result
        except ApiException as e:
            logger.error(f"Error fetching deployments: {e}")
            return self._mock_deployments()

    def get_nodes(self) -> list:
        if not self.connected:
            return self._mock_nodes()
        try:
            nodes = self.core_v1.list_node()
            result = []
            for n in nodes.items:
                alloc = n.status.allocatable or {}
                cap = n.status.capacity or {}
                result.append({
                    "name": n.metadata.name,
                    "cpu_allocatable": alloc.get("cpu", "0"),
                    "memory_allocatable": alloc.get("memory", "0"),
                    "cpu_capacity": cap.get("cpu", "0"),
                    "memory_capacity": cap.get("memory", "0"),
                })
            return result
        except ApiException as e:
            logger.error(f"Error fetching nodes: {e}")
            return self._mock_nodes()

    # ── Mock data for demo / offline mode ──────────────────────────────────

    def _mock_namespaces(self) -> list:
        return ["default", "kube-system", "monitoring", "production", "staging", "development"]

    def _mock_pods(self) -> list:
        import random
        pods = []
        ns_pods = {
            "production": ["api-server", "payment-service", "user-auth", "notification-svc", "cache-redis"],
            "staging": ["api-server-staging", "test-runner", "mock-backend"],
            "development": ["dev-api", "dev-frontend", "dev-db"],
            "monitoring": ["prometheus", "grafana", "alertmanager"],
            "default": ["nginx-ingress", "cert-manager"],
            "kube-system": ["coredns", "kube-proxy", "metrics-server"],
        }
        for ns, pod_names in ns_pods.items():
            for pname in pod_names:
                pods.append({
                    "name": f"{pname}-{random.randint(1000,9999)}",
                    "namespace": ns,
                    "status": random.choice(["Running", "Running", "Running", "Pending"]),
                    "node": f"node-{random.randint(1, 3)}",
                    "containers": [{
                        "name": pname,
                        "cpu_request": f"{random.choice([100,200,250,500])}m",
                        "memory_request": f"{random.choice([128,256,512,1024])}Mi",
                        "cpu_limit": f"{random.choice([500,1000,2000])}m",
                        "memory_limit": f"{random.choice([256,512,1024,2048])}Mi",
                    }]
                })
        return pods

    def _mock_deployments(self) -> list:
        import random
        return [
            {"name": "api-server", "namespace": "production", "replicas": 3, "available_replicas": 3, "ready_replicas": 3},
            {"name": "payment-service", "namespace": "production", "replicas": 2, "available_replicas": 2, "ready_replicas": 2},
            {"name": "user-auth", "namespace": "production", "replicas": 2, "available_replicas": 1, "ready_replicas": 1},
            {"name": "notification-svc", "namespace": "production", "replicas": 3, "available_replicas": 0, "ready_replicas": 0},
            {"name": "api-server-staging", "namespace": "staging", "replicas": 2, "available_replicas": 2, "ready_replicas": 2},
            {"name": "test-runner", "namespace": "staging", "replicas": 1, "available_replicas": 0, "ready_replicas": 0},
            {"name": "dev-api", "namespace": "development", "replicas": 1, "available_replicas": 1, "ready_replicas": 1},
            {"name": "prometheus", "namespace": "monitoring", "replicas": 1, "available_replicas": 1, "ready_replicas": 1},
            {"name": "grafana", "namespace": "monitoring", "replicas": 1, "available_replicas": 1, "ready_replicas": 1},
        ]

    def _mock_nodes(self) -> list:
        return [
            {"name": "node-1", "cpu_allocatable": "4", "memory_allocatable": "8Gi", "cpu_capacity": "4", "memory_capacity": "8Gi"},
            {"name": "node-2", "cpu_allocatable": "4", "memory_allocatable": "8Gi", "cpu_capacity": "4", "memory_capacity": "8Gi"},
            {"name": "node-3", "cpu_allocatable": "8", "memory_allocatable": "16Gi", "cpu_capacity": "8", "memory_capacity": "16Gi"},
        ]
