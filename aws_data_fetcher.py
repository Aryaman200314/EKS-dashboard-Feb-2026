"""Read-only AWS collection, except the explicitly enabled managed group upgrade."""

import hashlib
import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import closing, contextmanager
from datetime import UTC, datetime, timedelta

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

import config
from fleet import support
from kube import KUBE_FAILURES, automatic_nodes, fetch_inventory, kube_client

logger = logging.getLogger(__name__)

AWS_CONFIG = Config(
    connect_timeout=4, read_timeout=20, retries={"mode": "standard", "total_max_attempts": 3}
)
_credentials = {}
_role_locks = {}
_lock = threading.Lock()


def invalidate_session_cache(role_arn=None):
    with _lock:
        if role_arn is None:
            _credentials.clear()
            _role_locks.clear()
        else:
            _credentials.pop(role_arn, None)
            _role_locks.pop(role_arn, None)


def credentials(role):
    # Serialize renewals only within the same role. Do not hold the global
    # cache lock during STS network calls.
    while True:
        with _lock:
            lock = _role_locks.setdefault(role, threading.Lock())
        with lock:
            with _lock:
                if _role_locks.get(role) is not lock:
                    continue
                cached = _credentials.get(role)
                if cached and cached["Expiration"] > datetime.now(UTC) + timedelta(minutes=5):
                    return cached
            with closing(boto3.Session().client("sts", config=AWS_CONFIG)) as sts:
                value = sts.assume_role(RoleArn=role, RoleSessionName="eks-dashboard")[
                    "Credentials"
                ]
            with _lock:
                # Cache invalidation during a request retires its lock and its result.
                if _role_locks.get(role) is lock:
                    _credentials[role] = value
                    return value


def invalidate_if_expired(account_id, error):
    if isinstance(error, ClientError) and error.response["Error"]["Code"] in {
        "ExpiredToken",
        "ExpiredTokenException",
        "UnrecognizedClientException",
    }:
        invalidate_session_cache(config.ROLES[account_id])


def validate_role_exists(role):
    try:
        credentials(role)
        return True
    except (ClientError, BotoCoreError):
        return False


@contextmanager
def aws_client(service, account_id, region):
    if account_id not in config.ROLES or region not in config.REGIONS:
        raise PermissionError("Account or region is not configured")
    role = config.ROLES[account_id]
    value = credentials(role)
    session = boto3.Session(
        aws_access_key_id=value["AccessKeyId"],
        aws_secret_access_key=value["SecretAccessKey"],
        aws_session_token=value["SessionToken"],
    )
    try:
        with closing(session.client(service, region_name=region, config=AWS_CONFIG)) as client:
            yield client
    except ClientError as error:
        invalidate_if_expired(account_id, error)
        raise


@contextmanager
def cluster_client(account_id, region, name, endpoint, ca):
    with aws_client("sts", account_id, region) as sts, kube_client(sts, name, endpoint, ca) as api:
        yield api


def list_items(client, operation, key, **params):
    for page in client.get_paginator(operation).paginate(**params):
        yield from page.get(key, [])


def nodegroups(client, name):
    result = []
    for group in list_items(client, "list_nodegroups", "nodegroups", clusterName=name):
        ng = client.describe_nodegroup(clusterName=name, nodegroupName=group)["nodegroup"]
        result.append(
            {
                "name": group,
                "status": ng.get("status"),
                "amiType": ng.get("amiType"),
                "instanceTypes": ng.get("instanceTypes", []),
                "releaseVersion": ng.get("releaseVersion"),
                "version": ng.get("version"),
                "createdAt": ng.get("createdAt"),
                "desiredSize": ng.get("scalingConfig", {}).get("desiredSize"),
            }
        )
    return result


def addons(client, name):
    result = []
    for key in list_items(client, "list_addons", "addons", clusterName=name):
        addon = client.describe_addon(clusterName=name, addonName=key)["addon"]
        identities = addon.get("podIdentityAssociations") or []
        addon["pod_identity_display"] = ", ".join(a.rsplit("/", 1)[-1] for a in identities)
        addon["irsa_role_arn"] = addon.get("serviceAccountRoleArn")
        result.append(addon)
    return result


def profiles(client, name):
    return [
        {
            "name": key,
            "status": client.describe_fargate_profile(clusterName=name, fargateProfileName=key)[
                "fargateProfile"
            ]["status"],
        }
        for key in list_items(
            client, "list_fargate_profiles", "fargateProfileNames", clusterName=name
        )
    ]


def access_entries(client, name):
    entries = []
    for arn in list_items(client, "list_access_entries", "accessEntries", clusterName=name):
        params = {"clusterName": name, "principalArn": arn}
        entry = client.describe_access_entry(**params)["accessEntry"]
        policies = list_items(
            client, "list_associated_access_policies", "associatedAccessPolicies", **params
        )
        entries.append(
            {
                "principalArn": arn,
                "type": entry.get("type"),
                "username": entry.get("username"),
                "groups": entry.get("kubernetesGroups", []),
                "access_policies": [p["policyArn"].split("/")[-1] for p in policies],
            }
        )
    return entries


LOG_TYPES = ("api", "audit", "authenticator", "controllerManager", "scheduler")


def _process_cluster_data(raw):
    logging_groups = raw.get("logging", {}).get("clusterLogging", [])
    enabled = {
        name for group in logging_groups if group.get("enabled") for name in group.get("types", [])
    }
    vpc = raw.get("resourcesVpcConfig") or {}
    access = " and ".join(
        label for label in ("Public", "Private") if vpc.get(f"endpoint{label}Access")
    )
    insights = {
        "endpoint_access": {"access_type": access or "Unknown"},
        "logging_enabled": {
            "status": enabled.issuperset(LOG_TYPES),
            "enabled_logs": sorted(enabled),
            "missing_logs": sorted(set(LOG_TYPES) - enabled),
        },
    }
    issues = raw.get("health", {}).get("issues", [])
    mode = raw.get("computeConfig", {}).get("enabled", False)
    lifecycle = support(raw.get("version"))
    return {
        **{
            key: raw.get(key)
            for key in (
                "arn",
                "name",
                "endpoint",
                "roleArn",
                "version",
                "platformVersion",
                "region",
                "createdAt",
                "tags",
                "status",
                "certificateAuthority",
            )
        },
        "account_id": raw["arn"].split(":")[4],
        "access_config": raw.get("accessConfig", {}),
        "networking": vpc,
        "security_insights": insights,
        "health_issues": issues,
        "health_status_summary": "HAS_ISSUES" if issues else "HEALTHY",
        "upgrade_insight_status": "PASSING" if lifecycle == "Standard" else "NEEDS_ATTENTION",
        "is_nearing_eol_90_days": lifecycle == "Ends soon",
        "eks_auto_mode": "Enabled" if mode else "Disabled",
        "deletion_protection": "Enabled" if raw.get("deletionProtection") else "Disabled",
        "oidc_provider_url": raw.get("identity", {}).get("oidc", {}).get("issuer"),
    }


def get_single_cluster_details(account_id, region, name):
    with aws_client("eks", account_id, region) as client:
        raw = client.describe_cluster(name=name)["cluster"]
        data = _process_cluster_data(dict(raw, region=region))
        if (
            data["account_id"] != account_id
            or data["name"] != name
            or raw["arn"].split(":")[3] != region
        ):
            raise ValueError("Unexpected cluster identity")

        def inventory():
            with cluster_client(
                account_id, region, name, raw["endpoint"], raw["certificateAuthority"]["data"]
            ) as api:
                return fetch_inventory(api)

        missed = []
        with ThreadPoolExecutor(max_workers=5) as pool:
            jobs = {
                pool.submit(fn, client, name): key
                for key, fn in (
                    ("nodegroups_data", nodegroups),
                    ("addons", addons),
                    ("fargate_profiles", profiles),
                    ("access_entries", access_entries),
                )
            }
            jobs[pool.submit(inventory)] = "workloads"
            for job in as_completed(jobs):
                key = jobs[job]
                try:
                    data[key] = job.result()
                except (BotoCoreError, ClientError, *KUBE_FAILURES) as exc:
                    invalidate_if_expired(account_id, exc)
                    logger.warning(
                        "section_unavailable section=%s reason=%s", key, type(exc).__name__
                    )
                    missed.append(key)
        if "nodegroups_data" in data:
            data["nodegroups_data"].extend(automatic_nodes(data.get("workloads", {})))
        data["unavailable"] = missed
        return data


class NodegroupUnavailable(Exception):
    """The managed group was deleted or its state changed after collection."""


def upgrade_nodegroup_version(account_id, region, cluster_name, nodegroup_name):
    # Bound duplicate calls across retries with the AWS idempotency token.
    token = hashlib.sha256(
        f"{account_id}/{region}/{cluster_name}/{nodegroup_name}/{int(time.time()) // 300}".encode()
    ).hexdigest()
    with aws_client("eks", account_id, region) as client:
        target = {"clusterName": cluster_name, "nodegroupName": nodegroup_name}
        try:
            group = client.describe_nodegroup(**target)["nodegroup"]
            if group.get("status") != "ACTIVE":
                raise NodegroupUnavailable
            response = client.update_nodegroup_version(**target, clientRequestToken=token)
        except ClientError as exc:
            # EKS can receive another operation between the read and the update.
            if exc.response["Error"]["Code"] in {
                "ResourceNotFoundException",
                "ResourceInUseException",
            }:
                raise NodegroupUnavailable from exc
            raise
    return {
        "success": True,
        "updateId": response["update"]["id"],
        "message": "Node group upgrade initiated.",
    }
