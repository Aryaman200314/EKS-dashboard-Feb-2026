import json
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from unittest.mock import Mock

import pytest
from sqlalchemy import event
from sqlalchemy.exc import IntegrityError

import aws_data_fetcher as aws
import config
import database
import kube
import metrics
from fleet import END_DATES, support
from sample_data import samples
from workloads import public_workloads


def test_no_large_columns(seed):
    statements = []
    event.listen(
        database.engine,
        "before_cursor_execute",
        lambda conn, cursor, sql, *args: statements.append(sql),
    )
    with database.SessionLocal() as db:
        database.get_all_clusters_summary(db)
        database.get_cluster_details(db, seed["account_id"], seed["region"], seed["name"])
    assert all("workloads" not in sql for sql in statements)
    assert len(statements) == 6


def test_partial_sections_and_rollback(seed):
    target = seed["account_id"], seed["region"], seed["name"]
    with database.SessionLocal() as db:
        updated = dict(seed, unavailable=["nodegroups_data", "workloads"])
        del updated["workloads"], updated["nodegroups_data"]
        database.update_cluster_data(db, updated)
        assert len(database.get_cluster_details(db, *target)["nodegroups_data"]) == 1
        assert database.get_workloads(db, *target)["stale"]
        with pytest.raises(IntegrityError):
            database.update_cluster_data(db, dict(seed, name="conflict"))
        db.rollback()
        assert len(database.get_all_clusters_summary(db)) == 1


def test_legacy_snapshot_privacy():
    unsafe = {
        "metadata": {"name": "name", "annotations": {"unsafe": "sensitive"}},
        "spec": {"containers": [{"env": [{"value": "sensitive"}]}]},
        "data": {"key": "sensitive"},
        "stringData": {"key": "sensitive"},
    }
    cleaned = public_workloads(
        {
            "pods": [unsafe],
            "secrets": [unsafe],
            "config_maps": [unsafe],
            "map_nodes": [unsafe],
            "error": "sensitive",
        }
    )
    assert "sensitive" not in json.dumps(cleaned)
    assert cleaned["secrets"] == [{"metadata": {"name": "name"}}]


def test_lifecycle_boundaries():
    end = END_DATES["1.35"]
    assert support("1.35", end) == "Ended"
    assert support("1.35", end - timedelta(days=90)) == "Ends soon"
    assert support("1.35", end - timedelta(days=91)) == "Extended"
    assert support("1.35", date(2026, 12, 13)) == "Standard"
    assert support(None) == "Unknown" and support("1.9") == "Unknown"


def test_roles():
    role = "arn:aws:iam::123456789012:role/path/Inventory"
    assert config.parse_roles(" " + role) == {"123456789012": role}
    for bad in ["missing", role + "," + role, "arn:aws:iam::123456789012:user/Name"]:
        with pytest.raises(ValueError):
            config.parse_roles(bad)


def test_logging_and_ca():
    row = next(samples())
    raw = dict(
        row,
        logging={"clusterLogging": [{"types": aws.LOG_TYPES, "enabled": True}]},
        certificateAuthority={"data": "example"},
    )
    data = aws._process_cluster_data(raw)
    assert data["security_insights"]["logging_enabled"]["status"]
    assert data["certificateAuthority"] == raw["certificateAuthority"]


def test_metric_pagination_and_current():
    client = Mock()
    now = datetime.now(UTC)

    def page(stamp, value):
        return {"MetricDataResults": [{"Label": "a", "Timestamps": [stamp], "Values": [value]}]}

    client.get_paginator.return_value.paginate.return_value = [
        page(now, 0),
        page(now - timedelta(minutes=1), 2),
    ]
    series = metrics.fetch_series(client, "example", True)["a"]
    assert series["current_value"] == 0
    assert series["values"] == [0, 2]


def test_kube_client_cleanup_and_projection():
    sts = Mock()
    sts.generate_presigned_url.return_value = "https://example.invalid"
    with kube.kube_client(sts, "example", "https://test.eks.amazonaws.com", "Y2E=") as api:
        path = Path(api.configuration.ssl_ca_cert)
        assert path.read_bytes() == b"ca"
        assert api.configuration.auth_settings()["BearerToken"]["value"].startswith(
            "Bearer k8s-aws-v1."
        )
        response = Mock(status=200)
        response.read.return_value = (
            b'{"metadata":{},"items":[{"metadata":{"name":"alpha"},"data":{"token":"never"}}]}'
        )
        api.call_api = Mock(return_value=response)
        assert kube.read_pages(api, "secrets", None) == [{"metadata": {"name": "alpha"}}]
        assert "PartialObjectMetadata" in api.call_api.call_args.kwargs["header_params"]["Accept"]
        response.response.release_conn.assert_called_once()
    assert not path.exists()


def test_kube_pagination():
    from kubernetes import client

    with client.ApiClient() as api:

        def page(token):
            return client.V1PodList(
                metadata=client.V1ListMeta(_continue=token),
                items=[client.V1Pod(metadata=client.V1ObjectMeta(name="demo"))],
            )

        method = Mock(side_effect=[page("next"), page(None)])
        records = kube.read_pages(api, "pods", method)
        assert len(records) == 2 and records[0]["metadata"]["name"] == "demo"
        assert method.call_args.kwargs["_continue"] == "next"
