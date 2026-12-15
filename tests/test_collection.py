"""Exercise real SDK request models locally, with all provider transport replaced."""

import base64
import json
import secrets
from contextlib import closing, nullcontext
from datetime import UTC, datetime, timedelta
from unittest.mock import Mock
from urllib.parse import parse_qs, urlsplit

import botocore.session
from botocore.exceptions import ClientError
from botocore.stub import Stubber
from kubernetes import client

import aws_data_fetcher as aws
import config
import data_updater
import database
import kube
from workloads import RESOURCES


def test_real_model_signature_without_network():
    # Construct and sign the request in memory. There is no AWS transport call.
    session = botocore.session.get_session()
    session.set_credentials(secrets.token_hex(8), secrets.token_hex(20), secrets.token_urlsafe())
    with (
        closing(
            session.create_client(
                "sts", region_name="us-east-1", endpoint_url="https://sts.example.invalid"
            )
        ) as sts,
        kube.kube_client(sts, "demo", "https://test.eks.amazonaws.com", "Y2E=") as api,
    ):
        token = api.configuration.api_key["authorization"].split(".")[-1]
        decoded = base64.urlsafe_b64decode(token + "==").decode()
        query = parse_qs(urlsplit(decoded).query)
        assert "x-k8s-aws-id" in query["X-Amz-SignedHeaders"][0].split(";")
        assert query["Action"] == ["GetCallerIdentity"]


def test_kube_list_contract_and_partial_failure(monkeypatch):
    with client.ApiClient() as api:

        def pages(_api, kind, method):
            if kind == "pods":
                raise TimeoutError
            if kind not in {"secrets", "config_maps"}:
                assert callable(method)
            return []

        monkeypatch.setattr(kube, "read_pages", pages)
        result = kube.fetch_inventory(api)
    assert result.pop("unavailable") == ["pods"]
    assert set(result) == set(RESOURCES) - {"pods"}


def test_aws_scan_paginates_and_deduplicates(monkeypatch):
    session = botocore.session.get_session()
    session.set_credentials(secrets.token_hex(8), secrets.token_hex(20))
    with (
        closing(
            session.create_client(
                "eks", region_name="us-east-1", endpoint_url="https://eks.example.invalid"
            )
        ) as client,
        Stubber(client) as stub,
    ):
        stub.add_response("list_clusters", {"clusters": ["one"], "nextToken": "page2"}, {})
        stub.add_response("list_clusters", {"clusters": ["one", "two"]}, {"nextToken": "page2"})
        monkeypatch.setattr(aws, "aws_client", lambda *args: nullcontext(client))
        monkeypatch.setattr(config, "ROLES", {"123456789012": "example"})
        targets, failures = data_updater.discover()
        assert [t[-1] for t in targets] == ["one", "two"]
        assert failures == 0
        stub.assert_no_pending_responses()


def test_role_cache_expiry_and_denial(monkeypatch):
    role = "synthetic-role"
    now = datetime.now(UTC)
    denied = ClientError({"Error": {"Code": "AccessDenied", "Message": "denied"}}, "AssumeRole")
    sts = Mock()
    sts.assume_role.side_effect = [
        denied,
        denied,
        {"Credentials": {"Expiration": now + timedelta(hours=1)}},
    ]
    session = Mock()
    session.client.return_value = sts
    monkeypatch.setattr(aws.boto3, "Session", lambda: session)
    monkeypatch.setattr(aws, "_credentials", {role: {"Expiration": now - timedelta(seconds=1)}})
    assert not aws.validate_role_exists(role)
    assert not aws.validate_role_exists(role)
    assert aws.validate_role_exists(role)
    assert aws.validate_role_exists(role)
    assert sts.assume_role.call_count == 3
    assert sts.close.call_count == 3


def test_partial_snapshot_and_serialization(seed, monkeypatch):
    target = (seed["account_id"], seed["region"], seed["name"])
    eks = Mock()
    eks.describe_cluster.return_value = {
        "cluster": dict(
            seed, certificateAuthority={"data": "Y2E="}, accessConfig=seed["access_config"]
        )
    }
    monkeypatch.setattr(aws, "aws_client", lambda *args: nullcontext(eks))
    monkeypatch.setattr(aws, "cluster_client", lambda *args: nullcontext(Mock()))
    monkeypatch.setattr(aws, "fetch_inventory", Mock(side_effect=TimeoutError()))
    monkeypatch.setattr(aws, "nodegroups", Mock(side_effect=TimeoutError()))
    monkeypatch.setattr(aws, "list_items", lambda *args, **kw: [])
    assert data_updater.update_single_cluster_data(target)
    eks.describe_cluster.assert_called_once_with(name=target[-1])
    with database.SessionLocal() as db:
        cluster = database.get_cluster_details(db, *target)
        assert set(cluster["unavailable"]) == {"nodegroups_data", "workloads"}
        assert cluster["nodegroups_data"][0]["name"] == "general-purpose"
        assert cluster["access_config"]["authenticationMode"] == "API"
        assert cluster["certificateAuthority"]["data"] == "Y2E="
        assert database.get_workloads(db, *target)["stale"]


def test_no_workload_payloads_on_disk_or_api(seed, client):
    target = (seed["account_id"], seed["region"], seed["name"])
    data = {"secrets": [{"metadata": {"name": "a"}, "data": {"key": "should-never-appear"}}]}
    with database.SessionLocal() as db:
        row = database.update_cluster_data(db, dict(seed, workloads=data))
        assert "should-never-appear" not in json.dumps(row.workloads)
        # Previously collected snapshots may have contained cleartext data.
        row.workloads = data
        db.commit()
    result = client.get("/api/workloads/" + "/".join(target), auth=("viewer", config.VIEWER))
    assert result.status_code == 200 and "should-never-appear" not in result.text


def test_idempotent_upgrade_requests(monkeypatch):
    monkeypatch.setattr(aws.time, "time", lambda: 601)
    eks = Mock()
    eks.describe_nodegroup.return_value = {"nodegroup": {"status": "ACTIVE"}}
    eks.update_nodegroup_version.return_value = {"update": {"id": "one"}}
    monkeypatch.setattr(aws, "aws_client", lambda *args: nullcontext(eks))
    for _ in range(2):
        aws.upgrade_nodegroup_version("123456789012", "us-east-1", "my-cluster", "workers")
    tokens = [c.kwargs["clientRequestToken"] for c in eks.update_nodegroup_version.call_args_list]
    assert tokens[0] and tokens[0] == tokens[1]
