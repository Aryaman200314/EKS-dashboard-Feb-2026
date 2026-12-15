"""Regressions found during production-readiness review. All databases are synthetic."""

import asyncio
import hashlib
import json
import sqlite3
from contextlib import closing
from datetime import datetime
from unittest.mock import Mock

import pytest
from sqlalchemy import inspect
from sqlalchemy.orm import Session

import aws_data_fetcher as aws
import config
import data_updater
import database
import migrate_legacy
from sample_data import samples

ACCOUNT = "123456789012"
TARGET = (ACCOUNT, "us-east-1", "payments-prod")
KEY = "/" + "/".join(TARGET)
ADMIN = ("admin", config.ADMIN)


def legacy_cache(path):
    # Match the per-cluster naming and columns of master (53b4d17).
    db = database.make_engine("sqlite:///" + path.as_posix())
    registry = database.ClusterRegistry.__table__
    registry.create(db)
    db.dispose()
    with closing(sqlite3.connect(path)) as source, source:
        source.execute("ALTER TABLE cluster_registry ADD COLUMN table_name VARCHAR NOT NULL")
        source.execute("CREATE UNIQUE INDEX prefix ON cluster_registry(table_name)")
        for i, region in enumerate(("us-east-1", "us-west-2"), 1):
            prefix = "cluster_123456789012_" + region.replace("-", "_") + "_payments_prod"
            source.execute(
                "INSERT INTO cluster_registry (id,account_id,region,name,status,version,table_name,last_updated,workloads) VALUES(?,?,?,?,?,?,?,?,?)",
                (
                    i,
                    ACCOUNT,
                    region,
                    TARGET[-1],
                    "ACTIVE",
                    "1.35",
                    prefix,
                    "2026-01-02 09:00:00",
                    json.dumps(
                        {
                            "secrets": [
                                {"metadata": {"name": "example"}, "data": {"unsafe": "omitted"}}
                            ]
                        }
                    ),
                ),
            )
            for table in database.Base.metadata.sorted_tables:
                if table is registry:
                    continue
                columns = [c.name for c in table.columns if c.name != "cluster_id"]
                source.execute(f"CREATE TABLE {prefix}_{table.name} (" + ",".join(columns) + ")")
                key = "principal_arn" if table.name == "access_entries" else "name"
                source.execute(
                    f"INSERT INTO {prefix}_{table.name} (id,{key}) VALUES (?,?)",
                    (1, f"{table.name}-{region}"),
                )


def test_legacy_conversion_is_explicit_and_preserves_source(tmp_path, monkeypatch):
    source = tmp_path / "legacy.db"
    output = tmp_path / "converted.db"
    legacy_cache(source)
    before = hashlib.sha256(source.read_bytes()).digest()
    old = database.make_engine("sqlite:///" + source.as_posix())
    monkeypatch.setattr(database, "engine", old)
    with pytest.raises(RuntimeError, match="migrate_legacy"):
        database.create_db_and_tables()
    assert "nodegroups" not in inspect(old).get_table_names()
    old.dispose()
    assert migrate_legacy.migrate(source, output) == 2
    assert hashlib.sha256(source.read_bytes()).digest() == before
    with pytest.raises(FileExistsError):
        migrate_legacy.migrate(source, output)
    assert b"omitted" not in output.read_bytes()
    converted = database.make_engine("sqlite:///" + output.as_posix())
    with Session(converted) as db:
        for region in ("us-east-1", "us-west-2"):
            row = database.get_cluster_details(db, ACCOUNT, region, TARGET[-1])
            assert row["last_updated"] == datetime(2026, 1, 2, 9)
            assert row["nodegroups_data"][0]["name"] == "nodegroups-" + region
            assert row["addons"][0]["addonName"] == "addons-" + region
            assert row["fargate_profiles"][0]["name"] == "fargate_profiles-" + region
            assert row["access_entries"][0]["principalArn"] == "access_entries-" + region
        database.update_cluster_data(db, list(samples())[1])
        assert len(database.get_all_clusters_summary(db)) == 3
    converted.dispose()


def test_incomplete_legacy_conversion_never_publishes(tmp_path):
    source = tmp_path / "legacy.db"
    output = tmp_path / "broken.db"
    legacy_cache(source)
    with closing(sqlite3.connect(source)) as db, db:
        db.execute(
            "ALTER TABLE cluster_123456789012_us_west_2_payments_prod_addons RENAME TO orphan"
        )
    with pytest.raises(ValueError, match="Missing legacy"):
        migrate_legacy.migrate(source, output)
    assert not output.exists()


def test_bad_schema_prevents_false_readiness(tmp_path, monkeypatch):
    path = tmp_path / "bad.db"
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("CREATE TABLE cluster_registry(id INTEGER PRIMARY KEY)")
    engine = database.make_engine("sqlite:///" + path.as_posix())
    monkeypatch.setattr(database, "engine", engine)
    with pytest.raises(RuntimeError, match="schema"):
        database.create_db_and_tables()
    assert inspect(engine).get_table_names() == ["cluster_registry"]
    engine.dispose()


async def run_refresh(target=None):
    refresh = data_updater.Refresh()
    assert refresh.start(target)
    await refresh.task
    return refresh.status


@pytest.mark.parametrize(("failures", "expected"), [(0, "MISSING"), (1, "STALE")])
def test_unseen_inventory_is_marked_and_can_recover(client, seed, monkeypatch, failures, expected):
    monkeypatch.setattr(config, "ROLES", {ACCOUNT: "synthetic"})
    monkeypatch.setattr(config, "UPGRADES", True)
    monkeypatch.setattr(data_updater, "discover", lambda: ([], failures))
    with database.SessionLocal() as db:
        database.update_cluster_data(db, dict(seed, region="eu-west-2", arn="separate-region"))
        updated = database.get_cluster_details(db, *TARGET)["last_updated"]
    asyncio.run(run_refresh())
    with database.SessionLocal() as db:
        rows = {c["region"]: c for c in database.get_all_clusters_summary(db)}
        assert rows["us-east-1"]["status"] == expected
        assert rows["us-east-1"]["health_status_summary"] == "UNKNOWN"
        assert rows["eu-west-2"]["status"] == "ACTIVE"
        row = database.get_cluster_details(db, *TARGET)
        assert row["last_updated"] == updated and row["snapshot_warning"]
        assert row["nodegroups_data"][0]["name"] == "general-purpose"
        assert database.get_workloads(db, *TARGET)["stale"]
    assert "data-upgrade=" not in client.get("/clusters" + KEY, auth=ADMIN).text
    call = Mock(return_value={"success": True})
    monkeypatch.setattr(aws, "upgrade_nodegroup_version", call)
    response = client.post(
        "/api/upgrade-nodegroup",
        auth=ADMIN,
        headers={"X-Dashboard-Request": "1"},
        json={
            "accountId": ACCOUNT,
            "region": TARGET[1],
            "clusterName": TARGET[2],
            "nodegroupName": "general-purpose",
        },
    )
    assert response.status_code == 409
    call.assert_not_called()
    monkeypatch.setattr(aws, "get_single_cluster_details", lambda *args: seed)
    assert asyncio.run(run_refresh(TARGET))["state"] == "complete"
    with database.SessionLocal() as db:
        assert database.get_cluster_details(db, *TARGET)["status"] == "ACTIVE"
        assert not database.get_workloads(db, *TARGET).get("stale")


def test_refresh_provider_error_is_persistent(seed, monkeypatch):
    monkeypatch.setattr(aws, "get_single_cluster_details", Mock(side_effect=TimeoutError))
    assert asyncio.run(run_refresh(TARGET))["state"] == "failed"
    with database.SessionLocal() as db:
        assert database.get_cluster_details(db, *TARGET)["status"] == "STALE"


def test_retry_does_not_append_to_unavailable_data(seed):
    with database.SessionLocal() as db:
        database.update_cluster_data(
            db, dict(seed, unavailable=["nodegroups_data", "access_entries", "addons"])
        )
        database.update_cluster_data(
            db, dict(seed, unavailable=["nodegroups_data", "access_entries", "addons"])
        )
        cluster = database.get_cluster_details(db, *TARGET)
        for field in ("nodegroups_data", "access_entries", "addons"):
            assert len(cluster[field]) == 1


def test_provider_upgrade_conflict_returns_actionable_error(client, seed, monkeypatch):
    monkeypatch.setattr(config, "ROLES", {ACCOUNT: "synthetic"})
    monkeypatch.setattr(config, "UPGRADES", True)
    monkeypatch.setattr(
        aws, "upgrade_nodegroup_version", Mock(side_effect=aws.NodegroupUnavailable)
    )
    result = client.post(
        "/api/upgrade-nodegroup",
        json={
            "accountId": ACCOUNT,
            "region": TARGET[1],
            "clusterName": TARGET[2],
            "nodegroupName": "general-purpose",
        },
        headers={"X-Dashboard-Request": "1"},
        auth=ADMIN,
    )
    assert result.status_code == 409 and "Refresh" in result.json()["error"]
