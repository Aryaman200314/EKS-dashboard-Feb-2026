"""Regression coverage for the production review, using only synthetic responses."""

import json
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from datetime import UTC, datetime, timedelta
from threading import Event
from unittest.mock import Mock

import pytest
from botocore.exceptions import ClientError
from kubernetes import client
from urllib3.response import HTTPResponse

import aws_data_fetcher as aws
import kube
import metrics
from workloads import public_workloads


def test_inventory_round_trip_keeps_useful_fields_only():
    raw = {
        "nodes": [
            {
                "metadata": {
                    "labels": {"node-role.kubernetes.io/worker": "hidden", "other": "hidden"}
                },
                "status": {
                    "addresses": [
                        {"type": "InternalIP", "address": "10.0.0.1"},
                        {"type": "ExternalIP", "address": "hidden"},
                    ]
                },
            }
        ],
        "cron_jobs": [{"status": {"active": [{"uid": "hidden"}]}}],
        "pods": [{"status": {"containerStatuses": [{"restartCount": 2}, {"restartCount": 4}]}}],
        "secrets": [{"metadata": {"name": "test"}, "data": {"value": "hidden"}}],
    }
    for kind in ("services", "ingresses"):
        raw[kind] = [
            {
                "status": {
                    "loadBalancer": {
                        "ingress": [
                            {"ip": "10.0.0.2", "hostname": "example.invalid", "extra": "hidden"}
                        ]
                    }
                }
            }
        ]
    projected = public_workloads(raw)
    assert projected == public_workloads(projected)
    assert "hidden" not in json.dumps(projected)
    assert projected["nodes"][0]["metadata"]["labels"] == {"node-role.kubernetes.io/worker": ""}
    assert projected["nodes"][0]["status"]["addresses"] == [
        {"type": "InternalIP", "address": "10.0.0.1"}
    ]
    assert projected["cron_jobs"][0]["status"]["activeCount"] == 1
    assert projected["pods"][0]["restarts"] == 6
    for kind in ("services", "ingresses"):
        assert projected[kind][0]["status"]["loadBalancer"]["ingress"] == [
            {"ip": "10.0.0.2", "hostname": "example.invalid"}
        ]


def test_sdk_inventory_round_trip_including_pagination(monkeypatch):
    """Use the installed client's real serializers and replace only HTTP transport."""

    def reply(method, url, **kwargs):
        assert method == "GET"
        assert {k.lower(): v for k, v in kwargs["headers"].items()}[
            "authorization"
        ] == "Bearer synthetic"
        page = {"metadata": {}, "items": []}
        if "/secrets?" in url or "/configmaps?" in url:
            assert "PartialObjectMetadataList" in kwargs["headers"]["Accept"]
            page["items"].append({"metadata": {"name": "public"}, "data": {"value": "hidden"}})
        if "/pods?" in url:
            if "continue=" not in url:
                page["metadata"]["continue"] = "next"
            else:
                page["items"].append(
                    {
                        "metadata": {"name": "worker-1"},
                        "status": {"phase": "Running", "containerStatuses": []},
                    }
                )
        return HTTPResponse(
            status=200, headers={"Content-Type": "application/json"}, body=json.dumps(page).encode()
        )

    config = client.Configuration(host="https://cluster.example.invalid")
    config.api_key["authorization"] = "Bearer synthetic"
    with client.ApiClient(config) as api:
        monkeypatch.setattr(api.rest_client.pool_manager, "request", reply)
        result = kube.fetch_inventory(api)
    assert result["unavailable"] == []
    assert result["pods"][0]["status"]["phase"] == "Running"
    assert result["config_maps"] == result["secrets"] == [{"metadata": {"name": "public"}}]


@pytest.mark.parametrize(
    "endpoint",
    [
        "https://cluster.region.api.amazonwebservices.com.cn",
        "https://cluster.region.amazonwebservices.com.cn",
    ],
)
def test_china_endpoints(endpoint):
    sts = Mock()
    sts.generate_presigned_url.return_value = "https://sts.example.invalid"
    with kube.kube_client(sts, "example", endpoint, "Y2E=") as api:
        assert api.configuration.host == endpoint


@pytest.mark.parametrize(
    "endpoint",
    [
        "https://example.invalid",
        "http://test.eks.amazonaws.com",
        "https://test.eks.amazonaws.com/path",
        "https://test.eks.amazonaws.com:1234",
    ],
)
def test_reject_invalid_endpoints_before_signing(endpoint):
    sts = Mock()
    with pytest.raises(ValueError), kube.kube_client(sts, "example", endpoint, "Y2E="):
        pytest.fail("invalid endpoint accepted")
    sts.generate_presigned_url.assert_not_called()


def test_repeated_continuation_stops_instead_of_hanging():
    page = client.V1PodList(metadata=client.V1ListMeta(_continue="same"), items=[])
    method = Mock(side_effect=[page, page])
    with client.ApiClient() as api, pytest.raises(RuntimeError):
        kube.read_pages(api, "pods", method)


def test_cluster_metrics_use_supported_statistics_and_units():
    cloudwatch = Mock()
    now = datetime.now(UTC)
    paginator = cloudwatch.get_paginator.return_value.paginate
    paginator.return_value = [
        {
            "MetricDataResults": [
                {"Label": label, "StatusCode": "Complete", "Timestamps": [now], "Values": [0]}
                for label in metrics.CONTROL_PLANE
            ]
        }
    ]
    result = metrics.fetch_series(cloudwatch, "name", True)
    queries = {q["Label"]: q["MetricStat"] for q in paginator.call_args.kwargs["MetricDataQueries"]}
    assert queries["scheduler_pending_pods_ACTIVEQ"]["Stat"] == "Sum"
    assert queries["rest_client_requests_total"]["Metric"]["Namespace"] == "ContainerInsights"
    assert result["apiserver_storage_size_bytes"]["unit"] == "Bytes"
    assert result["apiserver_request_duration_seconds_GET_P99"]["unit"] == "Seconds"
    assert result["apiserver_request_total"]["unit"] == "Count"
    metrics.fetch_series(cloudwatch, "name", False)
    names = {
        q["MetricStat"]["Metric"]["MetricName"]
        for q in paginator.call_args.kwargs["MetricDataQueries"]
    }
    assert "node_status_condition_disk_pressure" in names
    assert "pod_number_of_container_restarts" not in names


@pytest.mark.parametrize(
    "entry",
    [
        {"StatusCode": "PartialData", "Timestamps": [], "Values": []},
        {"StatusCode": "Complete", "Timestamps": [], "Values": [0]},
        {"StatusCode": "Complete", "Timestamps": [datetime.now(UTC)], "Values": [float("inf")]},
    ],
)
def test_incomplete_or_malformed_cloudwatch_series_returns_provider_failure(entry):
    cloudwatch = Mock()
    cloudwatch.get_paginator.return_value.paginate.return_value = [
        {"MetricDataResults": [{"Label": "a", **entry}]}
    ]
    with pytest.raises(RuntimeError):
        metrics.fetch_series(cloudwatch, "name", False)


def test_legacy_inventory_with_explicit_null_fields():
    data = public_workloads({"endpoints": [{"subsets": [{"addresses": None}]}, {"subsets": None}]})
    assert data["endpoints"][0]["subsets"] == [{"addresses": []}]
    assert data["endpoints"][1]["subsets"] == []


@pytest.mark.parametrize("status", ["UPDATING", "DELETING", "DEGRADED", None])
def test_upgrade_refuses_stale_active_snapshot(monkeypatch, status):
    eks = Mock()
    eks.describe_nodegroup.return_value = {"nodegroup": {"status": status}}
    monkeypatch.setattr(aws, "aws_client", lambda *args: nullcontext(eks))
    with pytest.raises(aws.NodegroupUnavailable):
        aws.upgrade_nodegroup_version("123456789012", "us-east-1", "demo", "workers")
    eks.describe_nodegroup.assert_called_once_with(clusterName="demo", nodegroupName="workers")
    eks.update_nodegroup_version.assert_not_called()


@pytest.mark.parametrize(
    ("error", "stage"),
    [
        ("ResourceNotFoundException", "describe_nodegroup"),
        ("ResourceInUseException", "update_nodegroup_version"),
    ],
)
def test_upgrade_surfaces_provider_races(monkeypatch, error, stage):
    eks = Mock()
    eks.describe_nodegroup.return_value = {"nodegroup": {"status": "ACTIVE"}}
    getattr(eks, stage).side_effect = ClientError({"Error": {"Code": error}}, stage)
    monkeypatch.setattr(aws, "aws_client", lambda *args: nullcontext(eks))
    with pytest.raises(aws.NodegroupUnavailable):
        aws.upgrade_nodegroup_version("123456789012", "us-east-1", "demo", "workers")
    assert eks.update_nodegroup_version.call_count == int(stage == "update_nodegroup_version")


def test_partial_metric_completes_on_next_page():
    cloudwatch = Mock()
    now = datetime.now(UTC)
    paginator = cloudwatch.get_paginator.return_value.paginate
    paginator.return_value = [
        {
            "MetricDataResults": [
                {
                    "Label": "example",
                    "StatusCode": "PartialData",
                    "Timestamps": [now],
                    "Values": [0],
                }
            ]
        },
        {
            "MetricDataResults": [
                {"Label": "example", "StatusCode": "Complete", "Timestamps": [now], "Values": [1]}
            ]
        },
    ]
    result = metrics.fetch_series(cloudwatch, "demo", True)
    assert result["example"]["values"] == [0, 1]
    assert result["example"]["current_value"] == 0


def test_slow_role_assumption_does_not_stall_unrelated_metrics(monkeypatch):
    blocked, finish = Event(), Event()
    valid = {"Expiration": datetime.now(UTC) + timedelta(hours=1)}

    def assume_role(**kwargs):
        blocked.set()
        finish.wait(5)
        return {"Credentials": valid}

    sts = Mock()
    sts.assume_role.side_effect = assume_role
    monkeypatch.setattr(aws.boto3, "Session", lambda: Mock(client=lambda *args, **kwargs: sts))
    monkeypatch.setattr(aws, "_credentials", {"cached": valid})
    with ThreadPoolExecutor(2) as pool:
        first = pool.submit(aws.credentials, "loading")
        try:
            assert blocked.wait(3)
            assert pool.submit(aws.credentials, "cached").result(timeout=1) == valid
        finally:
            finish.set()
        assert first.result() == valid


def test_role_expiry_inside_subresource_collection_invalidates_cache(monkeypatch):
    role = "test-role"
    monkeypatch.setattr(aws.config, "ROLES", {"123456789012": role})
    monkeypatch.setattr(
        aws, "_credentials", {role: {"Expiration": datetime.now(UTC) + timedelta(hours=1)}}
    )
    eks = Mock()
    eks.describe_cluster.return_value = {
        "cluster": {"arn": "arn:aws:eks:us-east-1:123456789012:cluster/demo", "name": "demo"}
    }
    monkeypatch.setattr(aws, "aws_client", lambda *args: nullcontext(eks))
    monkeypatch.setattr(aws, "list_items", lambda *args, **kw: [])
    monkeypatch.setattr(
        aws,
        "addons",
        Mock(side_effect=ClientError({"Error": {"Code": "ExpiredToken"}}, "DescribeAddon")),
    )
    result = aws.get_single_cluster_details("123456789012", "us-east-1", "demo")
    assert "addons" in result["unavailable"]
    assert role not in aws._credentials


def test_invalidation_during_assumption_does_not_repopulate_stale_credentials(monkeypatch):
    old = {"Expiration": datetime.now(UTC) + timedelta(hours=1)}
    new = {"Expiration": datetime.now(UTC) + timedelta(hours=2)}
    sts = Mock()

    def assume_role(**kwargs):
        if sts.assume_role.call_count == 1:
            aws.invalidate_session_cache("new-role")
            return {"Credentials": old}
        return {"Credentials": new}

    sts.assume_role.side_effect = assume_role
    monkeypatch.setattr(aws.boto3, "Session", lambda: Mock(client=lambda *args, **kwargs: sts))
    monkeypatch.setattr(aws, "_credentials", {})
    assert aws.credentials("new-role") is new
    assert aws.credentials("new-role") is new
    assert sts.assume_role.call_count == 2
