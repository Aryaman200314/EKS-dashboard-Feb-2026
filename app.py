"""EKS fleet dashboard. Run with a single Uvicorn worker."""

import asyncio
import logging
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from typing import Annotated

import uvicorn
from botocore.exceptions import BotoCoreError, ClientError
from fastapi import Depends, FastAPI, HTTPException, Path, Request, WebSocket
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session
from starlette.exceptions import HTTPException as StarletteHTTPException

import aws_data_fetcher as aws
import config
import database
import streams
from access import Access
from data_updater import Refresh
from fleet import END_DATES, summarize
from metrics import fetch_series
from workloads import RESOURCES

logger = logging.getLogger(__name__)

Account = Annotated[str, Path(pattern=config.ACCOUNT_PATTERN)]
Region = Annotated[str, Path(pattern=config.REGION_PATTERN, max_length=32)]
Name = Annotated[str, Path(pattern=config.NAME_PATTERN)]
DB = Annotated[Session, Depends(database.get_db)]
KEY = "/{account_id}/{region}/{cluster_name}"


def initialize():
    database.create_db_and_tables()
    if config.DEMO:
        from sample_data import samples

        with database.SessionLocal() as db:
            for row in samples():
                database.update_cluster_data(db, row)


@asynccontextmanager
async def lifespan(app):
    await asyncio.to_thread(initialize)
    refresh = app.state.refresh = Refresh()
    scheduler = None
    if config.ROLES and config.SYNC_SECONDS and (config.ADMIN or config.VIEWER):
        scheduler = asyncio.create_task(refresh.schedule())
    try:
        yield
    finally:
        if scheduler:
            scheduler.cancel()
            await asyncio.gather(scheduler, return_exceptions=True)
        await refresh.shutdown()
        aws.invalidate_session_cache()
        database.engine.dispose()


app = FastAPI(title="EKS Dashboard", lifespan=lifespan, docs_url=None, redoc_url=None)
app.add_middleware(Access)
app.mount("/static", StaticFiles(directory=config.ROOT / "static"), name="static")
templates = Jinja2Templates(directory=config.ROOT / "templates")


def render(request, template, code=200, **values):
    return templates.TemplateResponse(
        request=request,
        name=template,
        status_code=code,
        context={
            "demo": config.DEMO,
            "can_sync": bool(config.ROLES and request.state.role == "admin"),
            "can_upgrade": config.UPGRADES
            and request.state.role == "admin"
            and not values.get("cluster", {}).get("snapshot_warning"),
            "refresh": request.app.state.refresh.status.copy(),
            "now": datetime.now(UTC).replace(tzinfo=None),
            **values,
        },
    )


@app.exception_handler(StarletteHTTPException)
async def http_error(request, exc):
    if request.url.path.startswith("/api/"):
        return JSONResponse({"error": exc.detail}, exc.status_code)
    return render(request, "error.html", exc.status_code, message=exc.detail)


@app.exception_handler(RequestValidationError)
async def invalid(request, exc):
    return await http_error(
        request, HTTPException(422, "Check the account, region, cluster name and request fields.")
    )


@app.exception_handler(SQLAlchemyError)
async def database_error(request, exc):
    if request.url.path == "/readyz":
        return JSONResponse({"status": "unavailable"}, 503)
    logger.error("database_failure reason=%s", type(exc).__name__)
    return await http_error(request, HTTPException(503, "Database unavailable. Try again shortly."))


async def aws_error(request, exc):
    logger.warning("provider_failure reason=%s", type(exc).__name__)
    return await http_error(
        request, HTTPException(502, "AWS request failed. Check permissions and connectivity.")
    )


for error in (ClientError, BotoCoreError):
    app.add_exception_handler(error, aws_error)


@app.get("/healthz")
def health():
    return {"status": "ok"}


@app.get("/readyz")
def ready(db: DB):
    if not (config.DEMO or config.ADMIN or config.VIEWER):
        return JSONResponse({"status": "unavailable"}, 503)
    db.execute(text("SELECT 1 FROM cluster_registry LIMIT 1"))
    return {"status": "ready"}


@app.get("/", response_class=HTMLResponse)
@app.get("/clusters", response_class=HTMLResponse)
def fleet_page(request: Request, db: DB):
    rows = database.get_all_clusters_summary(db)
    return render(
        request,
        "dashboard.html",
        overview=request.url.path == "/",
        clusters=rows,
        inventory=[
            {
                "name": row["name"],
                "account": row["account_id"],
                "region": row["region"],
                "status": row["status"],
                "health": row["health_status_summary"],
                "version": row["version"] or "Unknown",
                "support": row["support"],
                "updated": row["last_updated"].isoformat(timespec="seconds") + "Z"
                if row["last_updated"]
                else "",
            }
            for row in rows
        ],
        summary=summarize(rows),
    )


@app.get("/clusters" + KEY, response_class=HTMLResponse)
def detail(request: Request, db: DB, account_id: Account, region: Region, cluster_name: Name):
    cluster = database.get_cluster_details(db, account_id, region, cluster_name)
    if not cluster:
        raise HTTPException(404, "This cluster is not in the inventory.")
    return render(
        request,
        "cluster_detail.html",
        cluster=cluster,
        resources=RESOURCES,
        latest=next(reversed(END_DATES)),
        end=END_DATES.get(cluster["version"]),
        configured=account_id in config.ROLES and region in config.REGIONS,
    )


@app.get("/api/workloads" + KEY)
def workloads(db: DB, account_id: Account, region: Region, cluster_name: Name):
    result = database.get_workloads(db, account_id, region, cluster_name)
    if result is None:
        raise HTTPException(404, "Workloads are unavailable for this cluster.")
    return JSONResponse(result)


def configured(account, region):
    if account not in config.ROLES or region not in config.REGIONS:
        raise HTTPException(403, "Account or region is not configured.")


def live_target(account, region, name):
    configured(account, region)
    if not database.cluster_exists(account, region, name):
        raise HTTPException(404, "Cluster not found.")


@app.get("/api/metrics" + KEY)
@app.get("/api/control-plane-logs" + KEY)
def metrics(request: Request, account_id: Account, region: Region, cluster_name: Name):
    live_target(account_id, region, cluster_name)
    with aws.aws_client("cloudwatch", account_id, region) as cloudwatch:
        try:
            return JSONResponse(
                fetch_series(
                    cloudwatch,
                    cluster_name,
                    request.url.path.startswith("/api/control-plane-logs/"),
                )
            )
        except RuntimeError as exc:
            raise HTTPException(502, "CloudWatch data unavailable.") from exc


@app.get("/api/refresh-status")
async def refresh_status(request: Request):
    return request.app.state.refresh.status.copy()


def start_refresh(request, target=None):
    if not config.ROLES:
        raise HTTPException(409, "No collection roles configured.")
    refresh = request.app.state.refresh
    if not refresh.start(target):
        raise HTTPException(409, "Another refresh is already running.")
    return {"status": "success", "message": "Refresh started.", "id": refresh.status["id"]}


@app.post("/api/refresh-data", status_code=202)
async def refresh_all(request: Request):
    return start_refresh(request)


@app.post("/api/refresh-cluster" + KEY, status_code=202)
async def refresh_cluster(
    request: Request, account_id: Account, region: Region, cluster_name: Name
):
    target = (account_id, region, cluster_name)
    await asyncio.to_thread(live_target, *target)
    return start_refresh(request, target)


@app.post("/api/invalidate-cache")
def clear_cache():
    aws.invalidate_session_cache()
    return {"status": "success", "message": "AWS credential cache cleared."}


@app.post("/api/validate-roles")
def validate():
    aws.invalidate_session_cache()
    return {
        "status": "success",
        "results": [
            {"account_id": account, "role_arn": role, "valid": aws.validate_role_exists(role)}
            for account, role in config.ROLES.items()
        ],
    }


class Upgrade(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    accountId: str = Field(pattern=config.ACCOUNT_PATTERN)
    region: str = Field(pattern=config.REGION_PATTERN, max_length=32)
    clusterName: str = Field(pattern=config.NAME_PATTERN)
    nodegroupName: str = Field(pattern=config.NAME_PATTERN)


@app.post("/api/upgrade-nodegroup")
def upgrade(body: Upgrade):
    if not config.UPGRADES:
        raise HTTPException(403, "Upgrades are disabled.")
    configured(body.accountId, body.region)
    group = database.Nodegroup
    with database.SessionLocal() as db:
        entry = db.execute(
            select(group.status, database.ClusterRegistry.security_insights)
            .join(database.ClusterRegistry)
            .where(
                *database.match_cluster(body.accountId, body.region, body.clusterName),
                group.name == body.nodegroupName,
                group.is_karpenter_node.is_(False),
            )
        ).one_or_none()
    if (
        not entry
        or entry.status != "ACTIVE"
        or (entry.security_insights or {}).get("snapshot_state")
        or "nodegroups_data" in (entry.security_insights or {}).get("unavailable", [])
    ):
        raise HTTPException(409, "Select an active managed node group.")
    try:
        return aws.upgrade_nodegroup_version(
            body.accountId, body.region, body.clusterName, body.nodegroupName
        )
    except aws.NodegroupUnavailable as exc:
        raise HTTPException(
            409, "Node group is no longer active. Refresh the cluster before retrying."
        ) from exc


@app.websocket("/ws/events" + KEY)
async def events(websocket: WebSocket, account_id: Account, region: Region, cluster_name: Name):
    await streams.stream(websocket, (account_id, region, cluster_name))


@app.websocket("/ws/logs" + KEY + "/{namespace}/{pod_name}")
async def logs(
    websocket: WebSocket,
    account_id: Account,
    region: Region,
    cluster_name: Name,
    namespace: Annotated[str, Path(pattern=r"^[a-z0-9][-a-z0-9]{0,62}$")],
    pod_name: Annotated[str, Path(pattern=r"^[a-z0-9][-a-z0-9.]{0,252}$")],
):
    await streams.stream(websocket, (account_id, region, cluster_name), (namespace, pod_name))


if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=8000, ws="wsproto")
