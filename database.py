"""Persistence for the latest successful snapshot. Timestamps stored as UTC."""

from datetime import UTC, datetime

from sqlalchemy import (
    JSON,
    Boolean,
    Column,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    create_engine,
    event,
    inspect,
    select,
    update,
)
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session, declarative_base, defer, relationship, sessionmaker
from sqlalchemy.pool import StaticPool

import config
from config import DATABASE_URL
from fleet import support
from workloads import public_workloads


def make_engine(url):
    parsed = make_url(url)
    options = {"pool_pre_ping": True, "hide_parameters": True}
    if parsed.get_backend_name() == "sqlite":
        options["connect_args"] = {"check_same_thread": False, "timeout": 15}
        if parsed.database in (None, "", ":memory:"):
            options["poolclass"] = StaticPool
    engine = create_engine(url, **options)
    if parsed.get_backend_name() == "sqlite":
        event.listen(engine, "connect", enable_foreign_keys)
    return engine


def enable_foreign_keys(connection, record):
    connection.execute("PRAGMA foreign_keys = ON")


def utcnow():
    return datetime.now(UTC).replace(tzinfo=None)


def as_utc(value):
    if isinstance(value, str):
        value = datetime.fromisoformat(value)
    if value and value.tzinfo:
        return value.astimezone(UTC).replace(tzinfo=None)
    return value


engine = make_engine(DATABASE_URL)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()


# --- Master Clusters Registry ---
class ClusterRegistry(Base):
    __tablename__ = "cluster_registry"
    id = Column(Integer, primary_key=True, index=True)
    name = Column(String, index=True, nullable=False)
    account_id = Column(String, index=True, nullable=False)
    region = Column(String, index=True, nullable=False)
    arn = Column(String, unique=True)
    version = Column(String)
    platform_version = Column(String)
    endpoint = Column(String)
    status = Column(String)
    created_at = Column(DateTime)
    role_arn = Column(String)
    tags = Column(JSON)
    health_issues = Column(JSON)
    eks_auto_mode = Column(String)
    certificate_authority_data = Column(Text)
    networking = Column(JSON)
    oidc_provider_url = Column(String)
    security_insights = Column(JSON)
    workloads = Column(JSON)
    last_updated = Column(DateTime, default=utcnow)
    deletion_protection = Column(String)  # Enabled, Disabled - from AWS EKS cluster

    # Relationships
    nodegroups = relationship("Nodegroup", back_populates="cluster", cascade="all, delete-orphan")
    addons = relationship("Addon", back_populates="cluster", cascade="all, delete-orphan")
    fargate_profiles = relationship(
        "FargateProfile", back_populates="cluster", cascade="all, delete-orphan"
    )
    access_entries = relationship(
        "AccessEntry", back_populates="cluster", cascade="all, delete-orphan"
    )

    # Composite unique constraint: same cluster name can exist in different regions/accounts
    __table_args__ = (
        UniqueConstraint("name", "account_id", "region", name="uq_cluster_name_account_region"),
    )


# --- Standardized Subresource Tables ---
class Nodegroup(Base):
    __tablename__ = "nodegroups"
    id = Column(Integer, primary_key=True, index=True)
    cluster_id = Column(Integer, ForeignKey("cluster_registry.id"), index=True)
    name = Column(String, index=True)
    status = Column(String)
    ami_type = Column(String)
    instance_types = Column(JSON)
    release_version = Column(String)
    version = Column(String)
    created_at = Column(DateTime)
    desired_size = Column(Integer)
    is_karpenter_node = Column(Boolean, default=False)

    cluster = relationship("ClusterRegistry", back_populates="nodegroups")


class Addon(Base):
    __tablename__ = "addons"
    id = Column(Integer, primary_key=True, index=True)
    cluster_id = Column(Integer, ForeignKey("cluster_registry.id"), index=True)
    name = Column(String, index=True)
    version = Column(String)
    status = Column(String)
    pod_identity_display = Column(String)
    irsa_role_arn = Column(String)

    cluster = relationship("ClusterRegistry", back_populates="addons")


class FargateProfile(Base):
    __tablename__ = "fargate_profiles"
    id = Column(Integer, primary_key=True, index=True)
    cluster_id = Column(Integer, ForeignKey("cluster_registry.id"), index=True)
    name = Column(String, index=True)
    status = Column(String)

    cluster = relationship("ClusterRegistry", back_populates="fargate_profiles")


class AccessEntry(Base):
    __tablename__ = "access_entries"
    id = Column(Integer, primary_key=True, index=True)
    cluster_id = Column(Integer, ForeignKey("cluster_registry.id"), index=True)
    principal_arn = Column(String, index=True)
    type = Column(String)
    username = Column(String)
    groups = Column(JSON)
    access_policies = Column(JSON)

    cluster = relationship("ClusterRegistry", back_populates="access_entries")


# --- DB Setup & Utils ---
def create_db_and_tables():
    # create_all only adds absent tables. It cannot upgrade legacy columns or
    # connect per-cluster tables to the shared schema.
    schema = inspect(engine)
    existing = set(schema.get_table_names())
    for table in Base.metadata.sorted_tables:
        if table.name not in existing:
            continue
        actual = {c["name"] for c in schema.get_columns(table.name)}
        if table is ClusterRegistry.__table__ and "table_name" in actual:
            raise RuntimeError(
                "Legacy per-cluster schema. Stop writers and use migrate_legacy.py "
                "on an offline copy before starting this release."
            )
        if not {column.name for column in table.columns}.issubset(actual):
            raise RuntimeError(
                f"Incompatible database schema for {table.name}. Check the configured cache."
            )
    Base.metadata.create_all(bind=engine)


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


# --- CRUD Operations ---
def update_cluster_data(session: Session, cluster_data: dict):
    account_id = cluster_data.get("account_id")
    region = cluster_data.get("region")
    cluster_name = cluster_data.get("name")

    # Check if cluster exists in registry
    cluster = (
        session.query(ClusterRegistry)
        .options(defer(ClusterRegistry.workloads))
        .filter(
            ClusterRegistry.account_id == account_id,
            ClusterRegistry.region == region,
            ClusterRegistry.name == cluster_name,
        )
        .first()
    )

    if not cluster:
        cluster = ClusterRegistry(name=cluster_name, account_id=account_id, region=region)
        session.add(cluster)

    # Update cluster registry with latest data
    cluster.arn = cluster_data.get("arn")
    cluster.version = cluster_data.get("version")
    cluster.platform_version = cluster_data.get("platformVersion")
    cluster.endpoint = cluster_data.get("endpoint")
    cluster.status = cluster_data.get("status")

    cluster.created_at = as_utc(cluster_data.get("createdAt"))
    cluster.role_arn = (cluster_data.get("roleArn") or "").strip() or None
    cluster.tags = cluster_data.get("tags")
    cluster.health_issues = cluster_data.get("health_issues")
    cluster.eks_auto_mode = cluster_data.get("eks_auto_mode")
    cluster.deletion_protection = cluster_data.get("deletion_protection")
    cluster.networking = cluster_data.get("networking")
    cluster.oidc_provider_url = cluster_data.get("oidc_provider_url")
    # Keep successful sections when a subresource call fails. Flag older values in the UI.
    missing = set(cluster_data.get("unavailable") or [])
    if missing:
        cluster_data = {key: value for key, value in cluster_data.items() if key not in missing}
    cluster.security_insights = {
        **(cluster_data.get("security_insights") or {}),
        "access_config": cluster_data.get("access_config") or {},
        "unavailable": sorted(missing),
    }
    cluster.security_insights.pop("snapshot_state", None)
    if "workloads" not in missing or cluster.id is None:
        cluster.workloads = public_workloads(cluster_data.get("workloads"))
    cluster.certificate_authority_data = (cluster_data.get("certificateAuthority") or {}).get(
        "data"
    )
    cluster.last_updated = utcnow()

    if cluster.id is not None:
        for section, model in (
            ("nodegroups_data", Nodegroup),
            ("addons", Addon),
            ("fargate_profiles", FargateProfile),
            ("access_entries", AccessEntry),
        ):
            if section not in missing:
                session.query(model).filter(model.cluster_id == cluster.id).delete()

    # Add new nodegroups
    for ng in cluster_data.get("nodegroups_data", []):
        ng_created_at = as_utc(ng.get("createdAt"))
        session.add(
            Nodegroup(
                cluster=cluster,
                name=ng.get("name"),
                status=ng.get("status"),
                ami_type=ng.get("amiType"),
                instance_types=ng.get("instanceTypes"),
                release_version=ng.get("releaseVersion"),
                version=ng.get("version"),
                created_at=ng_created_at,
                desired_size=ng.get("desiredSize"),
                is_karpenter_node=ng.get("is_karpenter_node", False),
            )
        )

    # Add new addons
    for a in cluster_data.get("addons", []):
        session.add(
            Addon(
                cluster=cluster,
                name=a.get("addonName"),
                version=a.get("addonVersion"),
                status=a.get("status"),
                pod_identity_display=a.get("pod_identity_display"),
                irsa_role_arn=a.get("irsa_role_arn"),
            )
        )

    # Add new fargate profiles
    for f in cluster_data.get("fargate_profiles", []):
        session.add(FargateProfile(cluster=cluster, name=f.get("name"), status=f.get("status")))

    # Add new access entries
    for e in cluster_data.get("access_entries", []):
        session.add(
            AccessEntry(
                cluster=cluster,
                principal_arn=e.get("principalArn"),
                type=e.get("type"),
                username=e.get("username"),
                groups=e.get("groups") or [],
                access_policies=e.get("access_policies") or [],
            )
        )

    session.commit()
    return cluster


SNAPSHOT_WARNINGS = {
    "MISSING": "The most recent inventory did not include this cluster. Showing its last saved snapshot.",
    "STALE": "The most recent refresh could not verify this cluster. Showing its last saved snapshot.",
}


def flag_unseen(targets, discovery_failed):
    """Only mark records in the configured scope. Never delete on discovery."""
    seen = set(targets)
    c = ClusterRegistry
    with SessionLocal() as db:
        query = select(c.id, c.account_id, c.region, c.name, c.security_insights).where(
            c.account_id.in_(config.ROLES), c.region.in_(config.REGIONS)
        )
        state = "STALE" if discovery_failed else "MISSING"
        count = 0
        for row in db.execute(query):
            if (row.account_id, row.region, row.name) in seen:
                continue
            count += 1
            insights = row.security_insights or {}
            if insights.get("snapshot_state") != state:
                db.execute(
                    update(c)
                    .where(c.id == row.id)
                    .values(security_insights={**insights, "snapshot_state": state})
                )
        db.commit()
        return count


def flag_failed(target):
    c = ClusterRegistry
    with SessionLocal() as db:
        row = db.execute(
            select(c.id, c.security_insights).where(*match_cluster(*target))
        ).one_or_none()
        if row:
            db.execute(
                update(c)
                .where(c.id == row.id)
                .values(
                    security_insights={**(row.security_insights or {}), "snapshot_state": "STALE"}
                )
            )
            db.commit()


def get_all_clusters_summary(session: Session):
    c = ClusterRegistry
    query = select(
        c.name,
        c.account_id,
        c.region,
        c.version,
        c.status,
        c.created_at,
        c.last_updated,
        c.health_issues,
        c.security_insights["snapshot_state"].as_string().label("snapshot_state"),
    ).order_by(c.name, c.account_id, c.region)
    result = []
    for row in session.execute(query):
        lifecycle = support(row.version)
        result.append(
            {
                "name": row.name,
                "account_id": row.account_id,
                "region": row.region,
                "version": row.version,
                "status": row.snapshot_state or row.status or "UNKNOWN",
                "createdAt": row.created_at.isoformat() if row.created_at else None,
                "last_updated": row.last_updated,
                "support": lifecycle,
                "health_status_summary": "UNKNOWN"
                if row.snapshot_state or row.health_issues is None
                else ("HAS_ISSUES" if row.health_issues else "HEALTHY"),
                "upgrade_insight_status": "PASSING"
                if lifecycle == "Standard"
                else "NEEDS_ATTENTION",
            }
        )
    return result


def match_cluster(account_id, region, cluster_name):
    return (
        ClusterRegistry.account_id == account_id,
        ClusterRegistry.region == region,
        ClusterRegistry.name == cluster_name,
    )


def cluster_exists(account_id, region, cluster_name):
    with SessionLocal() as db:
        return (
            db.scalar(
                select(ClusterRegistry.id).where(*match_cluster(account_id, region, cluster_name))
            )
            is not None
        )


def get_workloads(session, account_id, region, cluster_name):
    data = session.execute(
        select(ClusterRegistry.workloads, ClusterRegistry.security_insights).where(
            *match_cluster(account_id, region, cluster_name)
        )
    ).one_or_none()
    if data is None:
        return None
    result = public_workloads(data.workloads)
    insights = data.security_insights or {}
    if result is not None and (
        insights.get("snapshot_state") or "workloads" in insights.get("unavailable", [])
    ):
        result["stale"] = True
    return result


def get_cluster_details(session: Session, account_id: str, region: str, cluster_name: str):
    cluster = (
        session.query(ClusterRegistry)
        .options(defer(ClusterRegistry.workloads))
        .filter(
            ClusterRegistry.account_id == account_id,
            ClusterRegistry.region == region,
            ClusterRegistry.name == cluster_name,
        )
        .first()
    )

    if not cluster:
        return None

    # Get cluster data from registry
    cluster_dict = {
        column.key: getattr(cluster, column.key)
        for column in cluster.__table__.columns
        if column.key != "workloads"
    }

    cluster_dict["createdAt"] = cluster.created_at
    cluster_dict["platformVersion"] = cluster.platform_version
    cluster_dict["certificateAuthority"] = {"data": cluster.certificate_authority_data}

    # Get subresources from relationships
    cluster_dict["nodegroups_data"] = [
        {
            "name": ng.name,
            "status": ng.status,
            "amiType": ng.ami_type,
            "instanceTypes": ng.instance_types,
            "releaseVersion": ng.release_version,
            "version": ng.version,
            "createdAt": ng.created_at.isoformat() if ng.created_at else None,
            "desiredSize": ng.desired_size,
            "is_karpenter_node": ng.is_karpenter_node,
        }
        for ng in cluster.nodegroups
    ]

    cluster_dict["addons"] = [
        {
            "addonName": a.name,
            "addonVersion": a.version,
            "status": a.status,
            "pod_identity_display": a.pod_identity_display,
            "irsa_role_arn": a.irsa_role_arn,
        }
        for a in cluster.addons
    ]

    cluster_dict["fargate_profiles"] = [
        {"name": f.name, "status": f.status} for f in cluster.fargate_profiles
    ]

    cluster_dict["access_entries"] = [
        {
            "principalArn": ae.principal_arn,
            "type": ae.type,
            "username": ae.username,
            "groups": ae.groups,
            "access_policies": ae.access_policies,
        }
        for ae in cluster.access_entries
    ]

    insights = cluster.security_insights or {}
    state = insights.get("snapshot_state")
    cluster_dict["snapshot_warning"] = SNAPSHOT_WARNINGS.get(state)
    if state in SNAPSHOT_WARNINGS:
        cluster_dict["status"] = state
    cluster_dict["access_config"] = insights.get("access_config") or {}
    cluster_dict["unavailable"] = insights.get("unavailable", [])
    cluster_dict["support"] = support(cluster.version)
    return cluster_dict
