"""Contracts established against ae282b1 using an isolated SQLite database."""

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

import database
from aws_data_fetcher import _process_cluster_data
from sample_data import samples


def test_same_name_in_another_region_is_distinct():
    engine = create_engine("sqlite://")
    database.Base.metadata.create_all(engine)
    row = next(samples())
    with Session(engine, autoflush=False) as db:
        database.update_cluster_data(db, row)
        database.update_cluster_data(db, dict(row, region="eu-west-2", arn="another"))
        database.update_cluster_data(db, dict(row, version="1.36"))
        assert len(database.get_all_clusters_summary(db)) == 2
        item = database.get_cluster_details(db, row["account_id"], row["region"], row["name"])
        assert item["version"] == "1.36"
        assert [g["desiredSize"] for g in item["nodegroups_data"]] == [3]
        assert item["addons"][0]["addonName"] == "vpc-cni"
        assert item["access_entries"][0]["access_policies"] == ["AmazonEKSViewPolicy"]
        assert database.get_cluster_details(db, row["account_id"], "other", row["name"]) is None


def test_health_and_protection():
    row = next(samples())
    data = _process_cluster_data(
        dict(
            row,
            computeConfig={"enabled": True},
            deletionProtection=True,
            health={"issues": [{"code": "example"}]},
        )
    )
    assert data["account_id"] == row["account_id"]
    assert data["health_status_summary"] == "HAS_ISSUES"
    assert data["eks_auto_mode"] == data["deletion_protection"] == "Enabled"
