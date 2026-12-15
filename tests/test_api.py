import base64
import json
import threading
import time
from contextlib import nullcontext
from unittest.mock import Mock
from urllib.parse import parse_qs, urlparse

import pytest
from botocore.exceptions import ClientError
from kubernetes import client as kube_client
from sqlalchemy.exc import OperationalError
from starlette.websockets import WebSocketDisconnect
from urllib3.response import HTTPResponse

import aws_data_fetcher as aws
import config
import data_updater
import database
import streams

ACCOUNT = "123456789012"
REGION = "us-east-1"
TARGET = (ACCOUNT, REGION, "payments-prod")
KEY = "/" + "/".join(TARGET)
ADMIN = ("admin", config.ADMIN)
VIEWER = ("viewer", config.VIEWER)
HEADERS = {"X-Dashboard-Request": "1"}
BODY = {
    "accountId": ACCOUNT,
    "region": REGION,
    "clusterName": TARGET[-1],
    "nodegroupName": "general-purpose",
}


@pytest.fixture
def live(monkeypatch):
    monkeypatch.setattr(config, "ROLES", {ACCOUNT: f"arn:aws:iam::{ACCOUNT}:role/Example"})


def test_empty_and_missing(client):
    assert client.get("/healthz").status_code == 200
    assert client.get("/readyz").status_code == 200
    assert "No clusters in inventory" in client.get("/", auth=VIEWER).text
    assert client.get("/clusters" + KEY, auth=VIEWER).status_code == 404
    assert client.get("/api/workloads" + KEY, auth=VIEWER).status_code == 404


@pytest.mark.parametrize(
    "path",
    [
        "/",
        "/clusters",
        "/openapi.json",
        "/api/workloads" + KEY,
        "/api/refresh-status",
        "/api/metrics" + KEY,
    ],
)
def test_private(client, path):
    assert client.get(path).status_code == 401
    assert client.get(path, auth=("admin", "incorrect")).status_code == 401


def test_rotation_and_no_config(client, monkeypatch):
    monkeypatch.setattr(config, "ADMIN", "")
    assert client.get("/", auth=ADMIN).status_code == 401
    monkeypatch.setattr(config, "VIEWER", "")
    assert client.get("/", auth=VIEWER).status_code == 503
    assert client.get("/readyz").status_code == 503


def test_cached_views_and_headers(client, seed):
    for path in ["/", "/clusters", "/clusters" + KEY, "/api/workloads" + KEY]:
        response = client.get(path, auth=VIEWER)
        assert response.status_code == 200
        assert "payments-prod" in response.text
        assert response.headers["cache-control"] == "no-store"
        assert "script-src 'self'" in response.headers["content-security-policy"]
    assert "general-purpose" in client.get("/clusters" + KEY, auth=ADMIN).text
    assert client.get("/api/metrics" + KEY, auth=VIEWER).status_code == 403


@pytest.mark.parametrize(
    "path",
    [
        "/api/invalidate-cache",
        "/api/validate-roles",
        "/api/refresh-data",
        "/api/refresh-cluster" + KEY,
        "/api/upgrade-nodegroup",
    ],
)
def test_mutation_permissions(client, path):
    assert client.post(path, auth=VIEWER, headers=HEADERS).status_code == 403
    assert (
        client.post(path, auth=ADMIN, headers={"Origin": "https://other.invalid"}).status_code
        == 403
    )
    assert client.post(path, auth=ADMIN).status_code == 403


@pytest.mark.parametrize(
    "change",
    [
        {"accountId": ""},
        {"region": "unknown"},
        {"nodegroupName": " "},
        {"clusterName": None},
        {"other": "field"},
    ],
)
def test_validation(client, change):
    response = client.post(
        "/api/upgrade-nodegroup", json=BODY | change, headers=HEADERS, auth=ADMIN
    )
    assert response.status_code == 422
    assert "input" not in response.text


def test_upgrade_gate(client, seed, live, monkeypatch):
    call = Mock(return_value={"success": True})
    monkeypatch.setattr(aws, "upgrade_nodegroup_version", call)

    def post(**data):
        return client.post("/api/upgrade-nodegroup", json=BODY | data, headers=HEADERS, auth=ADMIN)

    assert post().status_code == 403
    monkeypatch.setattr(config, "UPGRADES", True)
    assert post(nodegroupName="missing").status_code == 409
    assert post(accountId="000000000000").status_code == 403
    assert post().status_code == 200
    call.assert_called_once_with(*TARGET, "general-purpose")


def test_provider_failure_is_redacted(client, live, seed, monkeypatch):
    error = ClientError(
        {"Error": {"Code": "AccessDenied", "Message": "private-details"}}, "Example"
    )
    monkeypatch.setattr(aws, "aws_client", Mock(side_effect=error))
    result = client.get("/api/control-plane-logs" + KEY, auth=VIEWER)
    assert result.status_code == 502 and "private-details" not in result.text


def test_db_unavailable(client, monkeypatch):
    monkeypatch.setattr(
        database,
        "get_all_clusters_summary",
        Mock(side_effect=OperationalError("private", {}, Exception())),
    )
    result = client.get("/", auth=VIEWER)
    assert result.status_code == 503 and "private" not in result.text
    assert client.get("/healthz").status_code == 200


def finish(client):
    for _ in range(200):
        status = client.get("/api/refresh-status", auth=VIEWER).json()
        if status["state"] != "running":
            return status
        time.sleep(0.01)
    pytest.fail("Refresh did not finish")


def test_refresh_is_exclusive_and_nonblocking(client, seed, live, monkeypatch):
    gate = threading.Event()

    def slow(*args):
        gate.wait(4)
        return dict(seed, version="1.36")

    monkeypatch.setattr(aws, "get_single_cluster_details", slow)
    started = client.post("/api/refresh-cluster" + KEY, auth=ADMIN, headers=HEADERS)
    try:
        assert started.status_code == 202
        assert client.post("/api/refresh-data", auth=ADMIN, headers=HEADERS).status_code == 409
        assert client.get("/healthz").is_success
    finally:
        gate.set()
    status = finish(client)
    assert status["id"] == started.json()["id"] and status["state"] == "complete"
    with database.SessionLocal() as db:
        assert database.get_cluster_details(db, *TARGET)["version"] == "1.36"


@pytest.mark.parametrize(
    ("result", "expected"), [(([], 0), "complete"), (([], 1), "failed"), (([TARGET], 1), "partial")]
)
def test_partial_scan_keeps_cache(client, seed, live, monkeypatch, result, expected):
    monkeypatch.setattr(data_updater, "discover", lambda: result)
    monkeypatch.setattr(aws, "get_single_cluster_details", lambda *args: seed)
    assert client.post("/api/refresh-data", auth=ADMIN, headers=HEADERS).status_code == 202
    assert finish(client)["state"] == expected
    assert database.cluster_exists(*TARGET)


def test_credential_cache_and_validation(client, monkeypatch, live):
    monkeypatch.setattr(aws, "validate_role_exists", lambda role: False)
    assert not client.post("/api/validate-roles", auth=ADMIN, headers=HEADERS).json()["results"][0][
        "valid"
    ]
    aws._credentials.update({"default": {}, "other": {}})
    assert client.post("/api/invalidate-cache", auth=ADMIN, headers=HEADERS).is_success
    assert not aws._credentials


def socket_headers(user, origin="http://testserver"):
    return {
        "authorization": "Basic " + base64.b64encode(":".join(user).encode()).decode(),
        "origin": origin,
    }


def test_stream_permissions_and_success(client, monkeypatch):
    for headers in ({}, socket_headers(VIEWER), socket_headers(ADMIN, "https://other.invalid")):
        with (
            pytest.raises(WebSocketDisconnect),
            client.websocket_connect("/ws/events" + KEY, headers=headers),
        ):
            pytest.fail("Unexpected websocket")
    monkeypatch.setattr(streams, "messages", lambda *args: sample_messages())
    with client.websocket_connect(
        "/ws/logs" + KEY + "/default/pod-1", headers=socket_headers(ADMIN)
    ) as socket:
        assert socket.receive_text() == "message"


def sample_messages():
    yield "message"


def test_reject_old_nodegroup_after_partial_collection(client, seed, live, monkeypatch):
    monkeypatch.setattr(config, "UPGRADES", True)
    del seed["nodegroups_data"]
    with database.SessionLocal() as db:
        database.update_cluster_data(db, dict(seed, unavailable=["nodegroups_data"]))
    response = client.post("/api/upgrade-nodegroup", json=BODY, headers=HEADERS, auth=ADMIN)
    assert response.status_code == 409


def test_admin_can_read_stream_errors_safely(client):
    with client.websocket_connect("/ws/events" + KEY, headers=socket_headers(ADMIN)) as socket:
        assert socket.receive_json() == {
            "type": "ERROR",
            "message": "Stream unavailable. Check cluster access or reconnect.",
        }


@pytest.mark.parametrize("logs", [True, False], ids=["pod-logs", "cluster-events"])
def test_admin_stream_through_installed_kubernetes_sdk(client, seed, monkeypatch, logs):
    event = {
        "type": "ADDED",
        "object": {
            "metadata": {"name": "event-1", "resourceVersion": "1"},
            "involvedObject": {"name": "pod-1", "kind": "Pod"},
            "message": "Started pod",
            "type": "Normal",
        },
    }
    body = ("Pod ready" if logs else json.dumps(event)) + "\n"
    response = HTTPResponse(
        status=200,
        preload_content=False,
        headers={"Content-Type": "text/plain" if logs else "application/json"},
    )
    # Simulate two HTTP chunks and a remote EOF, including a split line.
    response.stream = Mock(return_value=iter([body[:4].encode(), body[4:].encode()]))
    request = Mock(return_value=response)
    path = "/ws/logs" + KEY + "/default/pod-1" if logs else "/ws/events" + KEY
    with kube_client.ApiClient(kube_client.Configuration(host="https://test.invalid")) as api:
        monkeypatch.setattr(api.rest_client.pool_manager, "request", request)
        monkeypatch.setattr(aws, "cluster_client", lambda *args: nullcontext(api))
        with client.websocket_connect(path, headers=socket_headers(ADMIN)) as socket:
            if logs:
                assert socket.receive_text() == "Pod ready"
            else:
                assert socket.receive_json() == event
            assert socket.receive()["type"] == "websocket.close"
    request.assert_called_once()
    method, url = request.call_args.args
    assert method == "GET"
    parsed = urlparse(url)
    params = parse_qs(parsed.query)
    if logs:
        assert parsed.path == "/api/v1/namespaces/default/pods/pod-1/log"
        assert params["follow"][0].lower() == "true"
        assert params["tailLines"] == ["200"]
    else:
        assert parsed.path == "/api/v1/events"
        assert params["watch"][0].lower() == "true"
        assert params["timeoutSeconds"] == ["300"]
    response.stream.assert_called_once()
    assert response.closed
