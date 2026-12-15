"""Offline SQLite conversion for the per-cluster tables in the original master branch."""

import argparse
import json
import os
import re
import sqlite3
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from sqlalchemy import URL

import database
from workloads import public_workloads


def copy_rows(source, target):
    registry = database.ClusterRegistry.__table__
    children = [table for table in database.Base.metadata.sorted_tables if table is not registry]
    columns = {row["name"] for row in source.execute("PRAGMA table_info(cluster_registry)")}
    if columns != {c.name for c in registry.columns} | {"table_name"}:
        raise ValueError("Expected a master-branch database with per-cluster tables.")
    tables = {row[0] for row in source.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    for table in children:
        if (
            table.name in tables
            and source.execute(f'SELECT 1 FROM "{table.name}" LIMIT 1').fetchone()
        ):
            raise ValueError(
                "Both legacy and shared tables contain data. Reconcile the copies first."
            )

    count = 0
    for row in source.execute("SELECT * FROM cluster_registry"):
        prefix = row["table_name"]
        expected = "cluster_" + re.sub(
            r"[^a-zA-Z0-9_]", "_", f"{row['account_id']}_{row['region']}_{row['name']}"
        )
        if prefix != expected:
            raise ValueError("Unexpected legacy table name. Check the source schema.")
        values = {c.name: row[c.name] for c in registry.columns}
        if values["workloads"]:
            values["workloads"] = json.dumps(public_workloads(json.loads(values["workloads"])))
        target.execute(
            "INSERT INTO cluster_registry ("
            + ",".join(values)
            + ") VALUES ("
            + ",".join("?" for _ in values)
            + ")",
            tuple(values.values()),
        )
        for table in children:
            name = f"{prefix}_{table.name}"
            if name not in tables:
                raise ValueError(f"Missing legacy {table.name} table for cluster ID {row['id']}.")
            keys = [c.name for c in table.columns if c.name not in {"id", "cluster_id"}]
            # Child IDs were local to each table. Allocate fresh IDs in the shared tables.
            records = source.execute(f'SELECT * FROM "{name}"')
            if {column[0] for column in records.description} != {*keys, "id"}:
                raise ValueError(f"Unexpected columns in legacy {table.name} table.")
            target.executemany(
                f'INSERT INTO "{table.name}" (cluster_id,'
                + ",".join(keys)
                + ") VALUES (?,"
                + ",".join("?" for _ in keys)
                + ")",
                ((row["id"], *(record[k] for k in keys)) for record in records),
            )
        count += 1
    return count


def migrate(source_path: Path, destination: Path):
    source_path = source_path.resolve(strict=True)
    destination = destination.absolute()
    if destination.exists():
        raise FileExistsError("Choose a new database file. Existing files are never replaced.")
    with TemporaryDirectory(dir=destination.parent) as directory:
        staging = Path(directory) / "v1.db"
        engine = database.make_engine(URL.create("sqlite", database=str(staging)))
        try:
            database.Base.metadata.create_all(engine)
        finally:
            engine.dispose()
        with (
            closing(sqlite3.connect(source_path.as_uri() + "?mode=ro", uri=True)) as source,
            closing(sqlite3.connect(staging)) as target,
        ):
            source.row_factory = sqlite3.Row
            source.execute("BEGIN")
            target.execute("PRAGMA foreign_keys=ON")
            with target:
                count = copy_rows(source, target)
                if (
                    target.execute("PRAGMA foreign_key_check").fetchone()
                    or target.execute("PRAGMA integrity_check").fetchone()[0] != "ok"
                ):
                    raise ValueError("Converted database failed integrity checks.")
        # Publish only a complete file. A racing destination creation also fails safely.
        staging.chmod(0o600)
        os.link(staging, destination)
    return count


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    try:
        total = migrate(args.source, args.destination)
    except (sqlite3.Error, OSError, ValueError) as exc:
        parser.error(str(exc))
    print(f"Converted {total} clusters into a new SQLite database. Source unchanged.")
