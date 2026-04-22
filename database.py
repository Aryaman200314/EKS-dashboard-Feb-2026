import os
import json
import re
from datetime import datetime
from sqlalchemy import create_engine, Column, Integer, String, DateTime, JSON, ForeignKey, Boolean, Text, UniqueConstraint
from sqlalchemy.orm import sessionmaker, Session, relationship
from sqlalchemy.ext.declarative import declarative_base

DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///./eks_dashboard.db")

engine = create_engine(DATABASE_URL, connect_args={"check_same_thread": False})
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
    last_updated = Column(DateTime, default=datetime.utcnow)
    deletion_protection = Column(String)  # Enabled, Disabled - from AWS EKS cluster
    
    # Relationships
    nodegroups = relationship("Nodegroup", back_populates="cluster", cascade="all, delete-orphan")
    addons = relationship("Addon", back_populates="cluster", cascade="all, delete-orphan")
    fargate_profiles = relationship("FargateProfile", back_populates="cluster", cascade="all, delete-orphan")
    access_entries = relationship("AccessEntry", back_populates="cluster", cascade="all, delete-orphan")

    # Composite unique constraint: same cluster name can exist in different regions/accounts
    __table_args__ = (
        UniqueConstraint('name', 'account_id', 'region', name='uq_cluster_name_account_region'),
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
    Base.metadata.create_all(bind=engine)

def get_db():
    db = SessionLocal()
    try: yield db
    finally: db.close()

# --- CRUD Operations ---
def update_cluster_data(session: Session, cluster_data: dict):
    account_id = cluster_data.get('account_id')
    region = cluster_data.get('region')
    cluster_name = cluster_data.get('name')
    
    # Check if cluster exists in registry
    cluster = session.query(ClusterRegistry).filter(
        ClusterRegistry.account_id == account_id,
        ClusterRegistry.region == region,
        ClusterRegistry.name == cluster_name
    ).first()

    if not cluster:
        cluster = ClusterRegistry(
            name=cluster_name,
            account_id=account_id,
            region=region
        )
        session.add(cluster)

    # Update cluster registry with latest data
    cluster.arn = cluster_data.get('arn')
    cluster.version = cluster_data.get('version')
    cluster.platform_version = cluster_data.get('platformVersion')
    cluster.endpoint = cluster_data.get('endpoint')
    cluster.status = cluster_data.get('status')

    created_at = cluster_data.get('createdAt')
    if isinstance(created_at, str):
        cluster.created_at = datetime.fromisoformat(created_at.replace('Z', '+00:00'))
    elif isinstance(created_at, datetime):
        cluster.created_at = created_at

    role_arn = cluster_data.get('roleArn')
    if isinstance(role_arn, str):
        cluster.role_arn = role_arn.replace('\n', ' ').strip()
    else:
        cluster.role_arn = None
    if cluster.role_arn and isinstance(cluster.role_arn, str):
        cluster.role_arn = cluster.role_arn.strip()

    cluster.tags = cluster_data.get('tags')
    cluster.health_issues = cluster_data.get('health_issues')
    cluster.eks_auto_mode = cluster_data.get('eks_auto_mode')
    cluster.deletion_protection = cluster_data.get('deletion_protection')
    cluster.networking = cluster_data.get('networking')
    cluster.oidc_provider_url = cluster_data.get('oidc_provider_url')
    cluster.security_insights = cluster_data.get('security_insights')
    cluster.workloads = cluster_data.get('workloads')

    if cluster_data.get('certificateAuthority'):
        cluster.certificate_authority_data = cluster_data['certificateAuthority'].get('data')

    cluster.last_updated = datetime.utcnow()

    # Clear existing subresources
    session.query(Nodegroup).filter(Nodegroup.cluster_id == cluster.id).delete()
    session.query(Addon).filter(Addon.cluster_id == cluster.id).delete()
    session.query(FargateProfile).filter(FargateProfile.cluster_id == cluster.id).delete()
    session.query(AccessEntry).filter(AccessEntry.cluster_id == cluster.id).delete()

    # Add new nodegroups
    for ng in cluster_data.get('nodegroups_data', []):
        ng_created_at = ng.get('createdAt')
        if isinstance(ng_created_at, str):
            ng_created_at = datetime.fromisoformat(ng_created_at.replace('Z', '+00:00'))

        session.add(Nodegroup(
            cluster=cluster,
            name=ng.get('name'),
            status=ng.get('status'),
            ami_type=ng.get('amiType'),
            instance_types=ng.get('instanceTypes'),
            release_version=ng.get('releaseVersion'),
            version=ng.get('version'),
            created_at=ng_created_at,
            desired_size=ng.get('desiredSize'),
            is_karpenter_node=ng.get('is_karpenter_node', False)
        ))

    # Add new addons
    for a in cluster_data.get('addons', []):
        session.add(Addon(
            cluster=cluster,
            name=a.get('addonName'),
            version=a.get('addonVersion'),
            status=a.get('status'),
            pod_identity_display=a.get('pod_identity_display'),
            irsa_role_arn=a.get('irsa_role_arn')
        ))

    # Add new fargate profiles
    for f in cluster_data.get('fargate_profiles', []):
        session.add(FargateProfile(
            cluster=cluster,
            name=f.get('name'),
            status=f.get('status')
        ))

    # Add new access entries
    for e in cluster_data.get('access_entries', []):
        session.add(AccessEntry(
            cluster=cluster,
            principal_arn=e.get('principalArn'),
            type=e.get('type'),
            username=e.get('username'),
            groups=e.get('groups') or [],
            access_policies=e.get('access_policies') or []
        ))

    session.commit()
    session.refresh(cluster)
    return cluster

def get_all_clusters_summary(session: Session):
    clusters = session.query(ClusterRegistry).all()
    
    result = []
    for i, c in enumerate(clusters, 1):
        health_status = "HEALTHY" if not c.health_issues else "HAS_ISSUES"
        upgrade_status = "PASSING" if c.version and c.version >= "1.29" else "NEEDS_ATTENTION"
        
        cluster_data = {
            "name": c.name, "account_id": c.account_id, "region": c.region, "version": c.version, "status": c.status,
            "createdAt": c.created_at.isoformat() if c.created_at else None,
            "health_status_summary": health_status,
            "upgrade_insight_status": upgrade_status,
        }
        
        result.append(cluster_data)
    
    return result

def get_cluster_details(session: Session, account_id: str, region: str, cluster_name: str):
    cluster = session.query(ClusterRegistry).filter(
        ClusterRegistry.account_id == account_id,
        ClusterRegistry.region == region,
        ClusterRegistry.name == cluster_name
    ).first()

    if not cluster:
        return None

    # Get cluster data from registry
    cluster_dict = {
        key: getattr(cluster, key)
        for key in cluster.__table__.columns.keys()
        if key != 'workloads'
    }

    cluster_dict['createdAt'] = cluster.created_at
    cluster_dict['platformVersion'] = cluster.platform_version
    cluster_dict['certificateAuthority'] = {'data': cluster.certificate_authority_data}

    # Get subresources from relationships
    cluster_dict['nodegroups_data'] = [
        {
            'name': ng.name,
            'status': ng.status,
            'amiType': ng.ami_type,
            'instanceTypes': ng.instance_types,
            'releaseVersion': ng.release_version,
            'version': ng.version,
            'createdAt': ng.created_at.isoformat() if ng.created_at else None,
            'desiredSize': ng.desired_size,
            'is_karpenter_node': ng.is_karpenter_node
        } for ng in cluster.nodegroups
    ]

    cluster_dict['addons'] = [
        {
            'addonName': a.name,
            'addonVersion': a.version,
            'status': a.status,
            'pod_identity_display': a.pod_identity_display,
            'irsa_role_arn': a.irsa_role_arn
        } for a in cluster.addons
    ]

    cluster_dict['fargate_profiles'] = [
        {'name': f.name, 'status': f.status}
        for f in cluster.fargate_profiles
    ]

    cluster_dict['access_entries'] = [
        {
            'principalArn': ae.principal_arn,
            'type': ae.type,
            'username': ae.username,
            'groups': ae.groups,
            'access_policies': ae.access_policies
        } for ae in cluster.access_entries
    ]

    # Workloads
    cluster_dict['workloads'] = cluster.workloads

    # Error handling for UI
    if cluster.workloads and cluster.workloads.get('error'):
        cluster_dict['workloads_error'] = cluster.workloads.get('error')
    else:
        cluster_dict['workloads_error'] = None

    return cluster_dict

def delete_cluster(session: Session, account_id: str, region: str, cluster_name: str):
    """Delete a cluster and its associated resources"""
    cluster = session.query(ClusterRegistry).filter(
        ClusterRegistry.account_id == account_id,
        ClusterRegistry.region == region,
        ClusterRegistry.name == cluster_name
    ).first()

    if cluster:
        # Relationships cascade="all, delete-orphan" will handle deleting subresources
        session.delete(cluster)
        session.commit()
        return True
    return False

