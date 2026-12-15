"""Bridge blocking Kubernetes watches to bounded, cancellable WebSocket connections."""

import asyncio
import json
import logging
from contextlib import suppress

from botocore.exceptions import BotoCoreError, ClientError
from fastapi import WebSocket, WebSocketDisconnect
from kubernetes import client, watch
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

import aws_data_fetcher as aws
import database
from kube import KUBE_FAILURES

logger = logging.getLogger(__name__)


def messages(target, watcher, pod):
    table = database.ClusterRegistry
    with database.SessionLocal() as db:
        info = db.execute(
            select(table.endpoint, table.certificate_authority_data).where(
                *database.match_cluster(*target)
            )
        ).one_or_none()
    if not info:
        raise ValueError("Unknown cluster")
    with aws.cluster_client(*target, *info) as api:
        core = client.CoreV1Api(api)
        try:
            if pod:
                yield from watcher.stream(
                    core.read_namespaced_pod_log,
                    name=pod[1],
                    namespace=pod[0],
                    tail_lines=200,
                    _request_timeout=(5, 35),
                )
            else:
                for event in watcher.stream(
                    core.list_event_for_all_namespaces,
                    timeout_seconds=300,
                    _request_timeout=(5, 35),
                ):
                    yield json.dumps({"type": event["type"], "object": event["raw_object"]})
        finally:
            watcher.stop()


async def stream(socket: WebSocket, target, pod=None):
    await socket.accept()
    watcher = watch.Watch()
    iterator = messages(target, watcher, pod)

    async def disconnected():
        while (await socket.receive())["type"] != "websocket.disconnect":
            continue

    listener = asyncio.create_task(disconnected())
    pending = None
    try:
        while True:
            pending = asyncio.create_task(asyncio.to_thread(next, iterator, None))
            await asyncio.wait({listener, pending}, return_when=asyncio.FIRST_COMPLETED)
            if listener.done() or pending.result() is None:
                break
            await socket.send_text(pending.result())
    except WebSocketDisconnect:
        pass
    except (BotoCoreError, ClientError, SQLAlchemyError, *KUBE_FAILURES) as exc:
        logger.warning("stream_failed reason=%s", type(exc).__name__)
        with suppress(WebSocketDisconnect, RuntimeError):
            message = "Stream unavailable. Check cluster access or reconnect."
            await socket.send_text(
                "ERROR: " + message if pod else json.dumps({"type": "ERROR", "message": message})
            )
    finally:
        listener.cancel()
        await asyncio.gather(listener, return_exceptions=True)
        await asyncio.to_thread(watcher.stop)
        if pending:
            await asyncio.gather(pending, return_exceptions=True)
        await asyncio.to_thread(iterator.close)
        with suppress(WebSocketDisconnect, RuntimeError):
            await socket.close()
