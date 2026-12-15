"""Repeatable, offline SQLite summary benchmark. No network or existing DB."""

import os
import tracemalloc
from statistics import median
from time import perf_counter

os.environ["DATABASE_URL"] = "sqlite://"
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

import database
from sample_data import samples


def main():
    engine = create_engine("sqlite://")
    database.Base.metadata.create_all(engine)
    with Session(engine) as db:
        db.add_all(
            database.ClusterRegistry(
                name=f"cluster-{i}",
                region="us-east-1",
                account_id="123456789012",
                version="1.35",
                status="ACTIVE",
                health_issues=[],
                workloads={"pods": next(samples())["workloads"]["pods"] * 12},
            )
            for i in range(120)
        )
        db.commit()

    def read():
        with Session(engine) as db:
            assert len(database.get_all_clusters_summary(db)) == 120

    read()
    durations = []
    for _ in range(9):
        start = perf_counter()
        read()
        durations.append((perf_counter() - start) * 1000)
    tracemalloc.start()
    read()
    peak = tracemalloc.get_traced_memory()[1]
    tracemalloc.stop()
    print(f"Summary median {median(durations):.2f} ms, peak {peak / 1024:.1f} KiB", durations)


if __name__ == "__main__":
    main()
