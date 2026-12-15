"""CloudWatch data series for the two monitoring tabs."""

from datetime import UTC, datetime, timedelta
from math import isfinite

CONTROL_PLANE = {
    # API Server Request Metrics
    "apiserver_request_total": ("apiserver_request_total", "Sum"),
    "apiserver_request_total_4XX": ("apiserver_request_total_4XX", "Sum"),
    "apiserver_request_total_5XX": ("apiserver_request_total_5XX", "Sum"),
    "apiserver_request_total_429": ("apiserver_request_total_429", "Sum"),
    # Retain the existing key for EKS's renamed physical etcd allocation metric.
    "apiserver_storage_size_bytes": ("etcd_mvcc_db_total_size_in_bytes", "Maximum"),
    "etcd_mvcc_db_total_size_in_use_in_bytes": (
        "etcd_mvcc_db_total_size_in_use_in_bytes",
        "Maximum",
    ),
    # REST Client Metrics
    "rest_client_requests_total": ("rest_client_requests_total", "Sum"),
    "rest_client_request_duration_seconds": ("rest_client_request_duration_seconds", "Average"),
    # Admission Controller
    "apiserver_admission_controller_admission_duration_seconds": (
        "apiserver_admission_controller_admission_duration_seconds",
        "Average",
    ),
    "apiserver_admission_controller_admission_duration_seconds_p50": (
        "apiserver_admission_controller_admission_duration_seconds",
        "p50",
    ),
    "apiserver_admission_controller_admission_duration_seconds_p90": (
        "apiserver_admission_controller_admission_duration_seconds",
        "p90",
    ),
    "apiserver_admission_controller_admission_duration_seconds_p99": (
        "apiserver_admission_controller_admission_duration_seconds",
        "p99",
    ),
    # Scheduler
    "scheduler_schedule_attempts_SCHEDULED": ("scheduler_schedule_attempts_SCHEDULED", "Sum"),
    "scheduler_schedule_attempts_UNSCHEDULABLE": (
        "scheduler_schedule_attempts_UNSCHEDULABLE",
        "Sum",
    ),
    "scheduler_schedule_attempts_ERROR": ("scheduler_schedule_attempts_ERROR", "Sum"),
    # Pending Pods Metrics
    "scheduler_pending_pods_GATED": ("scheduler_pending_pods_GATED", "Sum"),
    "scheduler_pending_pods_UNSCHEDULABLE": ("scheduler_pending_pods_UNSCHEDULABLE", "Sum"),
    "scheduler_pending_pods_ACTIVEQ": ("scheduler_pending_pods_ACTIVEQ", "Sum"),
    "scheduler_pending_pods_BACKOFF": ("scheduler_pending_pods_BACKOFF", "Sum"),
    # API Server Request Latency Metrics (P99) - Use exact CloudWatch metric names
    "apiserver_request_duration_seconds_GET_P99": (
        "apiserver_request_duration_seconds_GET_P99",
        "Average",
    ),
    "apiserver_request_duration_seconds_POST_P99": (
        "apiserver_request_duration_seconds_POST_P99",
        "Average",
    ),
    "apiserver_request_duration_seconds_PUT_P99": (
        "apiserver_request_duration_seconds_PUT_P99",
        "Average",
    ),
    "apiserver_request_duration_seconds_DELETE_P99": (
        "apiserver_request_duration_seconds_DELETE_P99",
        "Average",
    ),
    "apiserver_request_duration_seconds_LIST_P99": (
        "apiserver_request_duration_seconds_LIST_P99",
        "Average",
    ),
    "apiserver_request_duration_seconds_PATCH_P99": (
        "apiserver_request_duration_seconds_PATCH_P99",
        "Average",
    ),
    # API Server Current Inflight Requests - Use exact CloudWatch metric names
    "apiserver_current_inflight_requests_MUTATING": (
        "apiserver_current_inflight_requests_MUTATING",
        "Sum",
    ),
    "apiserver_current_inflight_requests_READONLY": (
        "apiserver_current_inflight_requests_READONLY",
        "Sum",
    ),
}

CONTAINER = {
    # Cluster Health
    "cluster_node_count": ("cluster_node_count", "Average"),
    "cluster_failed_node_count": ("cluster_failed_node_count", "Average"),
    # Container restarts require pod and namespace dimensions. Display snapshot
    # counts in Resources instead of requesting non-existent fleet aggregates.
    # Node Status & Capacity
    "node_status_condition_ready": ("node_status_condition_ready", "Sum"),
    "node_status_condition_disk_pressure": ("node_status_condition_disk_pressure", "Sum"),
    "node_status_condition_memory_pressure": ("node_status_condition_memory_pressure", "Sum"),
    "node_status_condition_pid_pressure": ("node_status_condition_pid_pressure", "Sum"),
    "node_number_of_running_pods": ("node_number_of_running_pods", "Average"),
    "node_allocatable_pods_utilization": ("node_allocatable_pods_utilization", "Average"),
    # Node Performance (with AVG and MAX)
    "node_cpu_utilization_avg": ("node_cpu_utilization", "Average"),
    "node_cpu_utilization_max": ("node_cpu_utilization", "Maximum"),
    "node_memory_utilization_avg": ("node_memory_utilization", "Average"),
    "node_memory_utilization_max": ("node_memory_utilization", "Maximum"),
    "node_filesystem_utilization": ("node_filesystem_utilization", "Average"),
    "node_network_total_bytes_avg": ("node_network_total_bytes", "Average"),
    "node_network_total_bytes_max": ("node_network_total_bytes", "Maximum"),
    # Pod Performance (with AVG and MAX)
    "pod_cpu_utilization_avg": ("pod_cpu_utilization", "Average"),
    "pod_cpu_utilization_max": ("pod_cpu_utilization", "Maximum"),
    "pod_memory_utilization_avg": ("pod_memory_utilization", "Average"),
    "pod_memory_utilization_max": ("pod_memory_utilization", "Maximum"),
    "pod_network_rx_bytes": ("pod_network_rx_bytes", "Average"),
    "pod_network_tx_bytes": ("pod_network_tx_bytes", "Average"),
    # Pod Utilization Over Pod Limit
    "pod_cpu_utilization_over_pod_limit_avg": ("pod_cpu_utilization_over_pod_limit", "Average"),
    "pod_cpu_utilization_over_pod_limit_max": ("pod_cpu_utilization_over_pod_limit", "Maximum"),
    "pod_memory_utilization_over_pod_limit_avg": (
        "pod_memory_utilization_over_pod_limit",
        "Average",
    ),
    "pod_memory_utilization_over_pod_limit_max": (
        "pod_memory_utilization_over_pod_limit",
        "Maximum",
    ),
    # Pod Status
    "pod_status_running": ("pod_status_running", "Average"),
    "pod_status_pending": ("pod_status_pending", "Average"),
    "pod_status_succeeded": ("pod_status_succeeded", "Average"),
    "pod_status_failed": ("pod_status_failed", "Average"),
    "pod_status_unknown": ("pod_status_unknown", "Average"),
    # Control Plane
    "apiserver_request_total": ("apiserver_request_total", "Sum"),
    "apiserver_request_duration_seconds": ("apiserver_request_duration_seconds", "Average"),
    "rest_client_requests_total": ("rest_client_requests_total", "Sum"),
    "rest_client_request_duration_seconds": ("rest_client_request_duration_seconds", "Average"),
    "apiserver_admission_controller_admission_duration_seconds": (
        "apiserver_admission_controller_admission_duration_seconds",
        "Average",
    ),
    "etcd_request_duration_seconds": ("etcd_request_duration_seconds", "Average"),
    "apiserver_storage_objects": ("apiserver_storage_objects", "Average"),
    "apiserver_storage_size_bytes": ("apiserver_storage_size_bytes", "Average"),
}


def namespace(name, control_plane):
    # Enhanced Container Insights publishes client and admission metrics separately.
    if control_plane and not name.startswith(("rest_client_", "apiserver_admission_controller_")):
        return "AWS/EKS"
    return "ContainerInsights"


def series_unit(label):
    # GetMetricData returns timestamps and samples without units.
    if "_seconds" in label:
        return "Seconds"
    if "_network_" in label and "_bytes" in label:
        return "Bytes/Second"
    if "_bytes" in label:
        return "Bytes"
    if "_utilization" in label:
        return "Percent"
    return "Count"


def fetch_series(client, cluster_name, control_plane):
    definitions = CONTROL_PLANE if control_plane else CONTAINER
    queries = [
        {
            "Id": f"m{i}",
            "Label": label,
            "MetricStat": {
                "Metric": {
                    "Namespace": namespace(name, control_plane),
                    "MetricName": name,
                    "Dimensions": [{"Name": "ClusterName", "Value": cluster_name}],
                },
                "Period": 300 if control_plane else 60,
                "Stat": stat,
            },
            "ReturnData": True,
        }
        for i, (label, (name, stat)) in enumerate(definitions.items())
    ]
    end = datetime.now(UTC)
    result = {}
    pages = client.get_paginator("get_metric_data").paginate(
        MetricDataQueries=queries,
        StartTime=end - timedelta(hours=6),
        EndTime=end,
        ScanBy="TimestampDescending",
    )
    incomplete = set()
    for page in pages:
        for entry in page["MetricDataResults"]:
            if entry.get("StatusCode") in ("Forbidden", "InternalError"):
                raise RuntimeError("CloudWatch request failed")
            label = entry["Label"]
            if entry.get("StatusCode") == "PartialData":
                incomplete.add(label)
            else:
                incomplete.discard(label)
            stamps, values = entry.get("Timestamps", []), entry.get("Values", [])
            if len(stamps) != len(values) or any(v is not None and not isfinite(v) for v in values):
                raise RuntimeError("Malformed CloudWatch series")
            series = result.setdefault(
                label, {"timestamps": [], "values": [], "unit": series_unit(label)}
            )
            series["timestamps"].extend(t.isoformat() for t in stamps)
            series["values"].extend(values)
    if incomplete:
        raise RuntimeError("CloudWatch returned partial data")
    if control_plane:
        for series in result.values():
            series["current_value"] = next((v for v in series["values"] if v is not None), None)
    return result
