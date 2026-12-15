"""Coordinate full and single-cluster refreshes within a single app process."""

import asyncio
import logging
from datetime import UTC, datetime
from uuid import uuid4

from botocore.exceptions import BotoCoreError, ClientError
from sqlalchemy.exc import SQLAlchemyError

import aws_data_fetcher as aws
import config
import database

logger = logging.getLogger(__name__)
SNAPSHOT_ERRORS = (
    SQLAlchemyError,
    BotoCoreError,
    ClientError,
    OSError,
    ValueError,
    LookupError,
    TypeError,
    RuntimeError,
)


def discover():
    targets = set()
    failures = 0
    for account in config.ROLES:
        for region in config.REGIONS:
            try:
                with aws.aws_client("eks", account, region) as client:
                    for name in aws.list_items(client, "list_clusters", "clusters"):
                        targets.add((account, region, name))
            except (BotoCoreError, ClientError, OSError, ValueError) as exc:
                logger.warning("discovery_failed region=%s reason=%s", region, type(exc).__name__)
                failures += 1
    return sorted(targets), failures


def update_single_cluster_data(target):
    snapshot = aws.get_single_cluster_details(*target)
    with database.SessionLocal() as db:
        database.update_cluster_data(db, snapshot)
    return bool(snapshot.get("unavailable") or snapshot.get("workloads", {}).get("unavailable"))


class Refresh:
    def __init__(self):
        self.task = None
        self.status = {"state": "idle"}
        self.stopping = False

    def start(self, target=None):
        # Set task before yielding, so concurrent API calls cannot both acquire a slot.
        if self.stopping or (self.task and not self.task.done()):
            return False
        self.status = {
            "state": "running",
            "id": uuid4().hex,
            "updated": 0,
            "failed": 0,
            "partial": 0,
        }
        self.task = asyncio.create_task(self.run(target))
        return True

    async def run(self, target):
        status = self.status
        try:
            if target:
                targets = [target]
            else:
                targets, status["failed"] = await asyncio.to_thread(discover)
                status["unseen"] = await asyncio.to_thread(
                    database.flag_unseen, targets, status["failed"] > 0
                )
            status["total"] = len(targets)
            # Serial writes work with SQLite. Each cluster has bounded parallel subresource reads.
            for item in targets:
                if self.stopping:
                    status["state"] = "interrupted"
                    return
                try:
                    incomplete = await asyncio.to_thread(update_single_cluster_data, item)
                    status["updated"] += 1
                    status["partial"] += int(incomplete)
                except SNAPSHOT_ERRORS as exc:
                    logger.error(
                        "snapshot_failed job=%s reason=%s", status["id"], type(exc).__name__
                    )
                    status["failed"] += 1
                    await asyncio.to_thread(database.flag_failed, item)
            if status["failed"] or status["partial"]:
                status["state"] = "partial" if status["updated"] else "failed"
            else:
                status["state"] = "complete"
        except SNAPSHOT_ERRORS as exc:
            logger.error("refresh_failed reason=%s", type(exc).__name__)
            status["state"] = "failed"
        finally:
            if status["state"] == "running":
                status["state"] = "failed"
            status["finished"] = datetime.now(UTC).isoformat()
            logger.info("refresh_finished %s", status)

    async def schedule(self):
        while True:
            self.start()
            await asyncio.sleep(config.SYNC_SECONDS)

    async def shutdown(self):
        self.stopping = True
        if self.task:
            await self.task
