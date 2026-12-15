"""Deterministic synthetic fleet for offline demos and UI tests."""

from datetime import UTC, datetime, timedelta

NAMES = (
    "payments-prod",
    "analytics-prod",
    "core-services",
    "checkout-staging",
    "platform-dev",
    "data-pipeline",
    "search-prod",
    "edge-gateway",
    "inventory-prod",
    "orders-staging",
    "ml-training",
    "observability",
    "billing-prod",
    "web-staging",
    "backend-dev",
    "catalog-prod",
    "stream-workers",
    "platform-prod",
    "identity-prod",
    "sandbox-dev",
    "notifications",
    "api-staging",
    "customer-prod",
    "reporting-dev",
)
REGIONS = ("us-east-1", "us-west-2", "eu-west-1", "ap-south-1", "eu-central-1")


def samples():
    now = datetime.now(UTC)
    for i, name in enumerate(NAMES):
        region = REGIONS[
            (0, 1, 0, 2, 3, 1, 0, 4, 2, 0, 1, 3, 0, 2, 1, 0, 4, 3, 0, 1, 2, 0, 1, 0)[i]
        ]
        account = ("123456789012", "234567890123", "345678901234", "456789012345")[i % 4]
        version = (
            "1.35",
            "1.34",
            "1.36",
            "1.35",
            "1.37",
            "1.35",
            "1.36",
            "1.33",
            "1.35",
            "1.36",
            "1.34",
            "1.35",
        )[i % 12]
        created = now - timedelta(days=400 - i * 12)
        yield {
            "name": name,
            "account_id": account,
            "region": region,
            "arn": f"arn:aws:eks:{region}:{account}:cluster/{name}",
            "version": version,
            "platformVersion": "eks.12",
            "createdAt": created,
            "status": "UPDATING" if i == 3 else "ACTIVE",
            "endpoint": f"https://{name}.example.invalid",
            "tags": {"team": "platform", "environment": name.split("-")[-1]},
            "health_issues": [
                {
                    "code": "InsufficientFreeAddresses",
                    "message": "Check available IP addresses in the cluster subnets.",
                }
            ]
            if i in (1, 7, 14)
            else [],
            "eks_auto_mode": "Disabled",
            "deletion_protection": "Enabled",
            "networking": {
                "vpcId": "vpc-0abc123",
                "endpointPublicAccess": False,
                "endpointPrivateAccess": True,
                "subnetIds": ["subnet-01", "subnet-02"],
            },
            "access_config": {"authenticationMode": "API"},
            "security_insights": {
                "endpoint_access": {"access_type": "Private"},
                "logging_enabled": {"enabled_logs": ["api", "audit", "authenticator"]},
            },
            "nodegroups_data": [
                {
                    "name": "general-purpose",
                    "version": version,
                    "desiredSize": 3,
                    "status": "ACTIVE",
                    "instanceTypes": ["m6i.large"],
                    "amiType": "AL2023_x86_64_STANDARD",
                    "createdAt": created,
                }
            ],
            "addons": [{"addonName": "vpc-cni", "addonVersion": "v1.20.0", "status": "ACTIVE"}],
            "access_entries": [
                {
                    "principalArn": f"arn:aws:iam::{account}:role/PlatformReader",
                    "type": "STANDARD",
                    "access_policies": ["AmazonEKSViewPolicy"],
                }
            ],
            "workloads": {
                "pods": [
                    {
                        "metadata": {
                            "name": f"{name}-{j:02}",
                            "namespace": "default" if j % 2 else "platform",
                            "creationTimestamp": created.isoformat(),
                        },
                        "status": {"phase": "Running", "podIP": f"10.0.0.{j + 1}"},
                        "spec": {"nodeName": "worker-01"},
                        "restarts": 0,
                    }
                    for j in range(26)
                ],
                "nodes": [
                    {
                        "metadata": {
                            "name": "worker-01",
                            "labels": {"node.kubernetes.io/instance-type": "m6i.large"},
                        },
                        "status": {
                            "nodeInfo": {"kubeletVersion": f"v{version}.1"},
                            "conditions": [{"type": "Ready", "status": "True"}],
                        },
                    }
                ],
                "services": [
                    {
                        "metadata": {"name": "gateway", "namespace": "platform"},
                        "spec": {"type": "ClusterIP"},
                    }
                ],
            },
        }
