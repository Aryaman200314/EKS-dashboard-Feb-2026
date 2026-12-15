"""Short-lived Kubernetes clients and bounded inventory reads."""

import base64
import json
import logging
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import contextmanager
from tempfile import NamedTemporaryFile
from urllib.parse import urlencode, urlsplit

from kubernetes import client
from kubernetes.client.exceptions import ApiException
from urllib3.exceptions import HTTPError

from workloads import project

logger = logging.getLogger(__name__)
KUBE_FAILURES = (ApiException, HTTPError, OSError, RuntimeError, ValueError, KeyError, TypeError)


@contextmanager
def kube_client(sts, name, endpoint, ca):
    url = urlsplit(endpoint)
    if (
        url.scheme != "https"
        or not url.hostname
        or url.username is not None
        or url.port not in (None, 443)
        or url.path not in ("", "/")
        or url.query
        or url.fragment
        or not url.hostname.endswith(
            (".eks.amazonaws.com", ".eks.amazonaws.com.cn", ".api.aws", ".amazonwebservices.com.cn")
        )
    ):
        raise ValueError("Missing or unsupported cluster endpoint")

    def include_cluster(request, **kwargs):
        request.headers["x-k8s-aws-id"] = name

    sts.meta.events.register("before-sign.sts.GetCallerIdentity", include_cluster)
    presigned = sts.generate_presigned_url("get_caller_identity", ExpiresIn=60, HttpMethod="GET")
    token = "k8s-aws-v1." + base64.urlsafe_b64encode(presigned.encode()).decode().rstrip("=")
    cfg = client.Configuration()
    cfg.host = endpoint.rstrip("/")
    cfg.api_key["authorization"] = f"Bearer {token}"
    cfg.retries = 1
    with NamedTemporaryFile(suffix=".crt", delete_on_close=False) as cert:
        cert.write(base64.b64decode(ca, validate=True))
        cert.close()
        cfg.ssl_ca_cert = cert.name
        with client.ApiClient(cfg) as api:
            yield api


def read_pages(api, key, method):
    result = []
    token = None
    seen = set()
    while True:
        if key in ("secrets", "config_maps"):
            # Metadata-only content negotiation. Never request Secret or ConfigMap payloads.
            params = [("limit", 500)]
            if token:
                params.append(("continue", token))
            url = (
                api.configuration.host + "/api/v1/" + key.replace("_", "") + "?" + urlencode(params)
            )
            response = api.call_api(
                "GET",
                url,
                header_params={
                    "Authorization": api.configuration.api_key["authorization"],
                    "Accept": "application/json;as=PartialObjectMetadataList;g=meta.k8s.io;v=v1",
                },
                _request_timeout=(5, 30),
            )
            try:
                if response.status != 200:
                    raise RuntimeError("Metadata unavailable")
                page = json.loads(response.read())
            finally:
                response.response.close()
                response.response.release_conn()
            token = page["metadata"].get("continue")
            result.extend(project(key, item) for item in page["items"])
        else:
            page = method(limit=500, _continue=token, _request_timeout=(5, 30), timeout_seconds=30)
            token = page.metadata.var_continue
            result.extend(project(key, api.sanitize_for_serialization(item)) for item in page.items)
        if not token:
            return result
        if token in seen:
            raise RuntimeError("Repeated Kubernetes continuation token")
        seen.add(token)


def fetch_inventory(api):
    core = client.CoreV1Api(api)
    apps = client.AppsV1Api(api)
    batch = client.BatchV1Api(api)
    storage = client.StorageV1Api(api)
    methods = {
        "pods": core.list_pod_for_all_namespaces,
        "services": core.list_service_for_all_namespaces,
        "ingresses": client.NetworkingV1Api(api).list_ingress_for_all_namespaces,
        "nodes": core.list_node,
        "deployments": apps.list_deployment_for_all_namespaces,
        "replica_sets": apps.list_replica_set_for_all_namespaces,
        "daemon_sets": apps.list_daemon_set_for_all_namespaces,
        "stateful_sets": apps.list_stateful_set_for_all_namespaces,
        "jobs": batch.list_job_for_all_namespaces,
        "cron_jobs": batch.list_cron_job_for_all_namespaces,
        "hpas": client.AutoscalingV2Api(api).list_horizontal_pod_autoscaler_for_all_namespaces,
        "priority_classes": client.SchedulingV1Api(api).list_priority_class,
        "config_maps": None,
        "secrets": None,
        "endpoints": core.list_endpoints_for_all_namespaces,
        "persistent_volume_claims": core.list_persistent_volume_claim_for_all_namespaces,
        "persistent_volumes": core.list_persistent_volume,
        "storage_classes": storage.list_storage_class,
        "csi_nodes": storage.list_csi_node,
        "csi_drivers": storage.list_csi_driver,
    }
    data = {"unavailable": []}
    with ThreadPoolExecutor(max_workers=5) as pool:
        jobs = {pool.submit(read_pages, api, key, method): key for key, method in methods.items()}
        for job in as_completed(jobs):
            key = jobs[job]
            try:
                data[key] = job.result()
            except KUBE_FAILURES as error:
                logger.warning("resource_unavailable kind=%s reason=%s", key, type(error).__name__)
                data["unavailable"].append(key)
    if len(data["unavailable"]) == len(methods):
        raise RuntimeError("Workloads unavailable")
    return data


def automatic_nodes(workloads):
    for node in workloads.get("nodes", []):
        meta = node["metadata"]
        labels = meta["labels"]
        status = node["status"]
        if not (
            labels.get("karpenter.sh/nodepool")
            or labels.get("karpenter.sh/provisioner-name")
            or labels.get("eks.amazonaws.com/compute-type") == "auto"
        ):
            continue
        ready = any(
            c.get("type") == "Ready" and c.get("status") == "True" for c in status["conditions"]
        )
        yield {
            "name": meta.get("name"),
            "desiredSize": 1,
            "is_karpenter_node": True,
            "status": "Ready" if ready else "NotReady",
            "createdAt": meta.get("creationTimestamp"),
            "version": status["nodeInfo"].get("kubeletVersion"),
            "amiType": "AUTO-MODE",
            "instanceTypes": [labels.get("node.kubernetes.io/instance-type", "unknown")],
        }
