"""Never use workstation AWS settings, .env, or an existing database in tests."""

import os
import secrets

import pytest

os.environ.update(
    PYTHON_DOTENV_DISABLED="1",
    AWS_EC2_METADATA_DISABLED="true",
    AWS_TARGET_ACCOUNTS_ROLES="",
    AWS_REGIONS="us-east-1",
    DATABASE_URL="sqlite://",
    SYNC_INTERVAL_SECONDS="0",
    ENABLE_UPGRADES="false",
    DASHBOARD_DEMO="false",
    DASHBOARD_ADMIN_PASSWORD=secrets.token_urlsafe(),
    DASHBOARD_VIEWER_PASSWORD=secrets.token_urlsafe(),
)


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    import boto3
    from sqlalchemy.orm import sessionmaker

    import database

    def reject_aws(*args, **kwargs):
        pytest.fail("Unexpected AWS client creation")

    monkeypatch.setattr(boto3.Session, "client", reject_aws)
    engine = database.make_engine("sqlite:///" + (tmp_path / "test.db").as_posix())
    monkeypatch.setattr(database, "engine", engine)
    monkeypatch.setattr(database, "SessionLocal", sessionmaker(autoflush=False, bind=engine))
    database.create_db_and_tables()
    yield
    engine.dispose()


@pytest.fixture
def client():
    from fastapi.testclient import TestClient

    from app import app

    with TestClient(app) as http:
        yield http


@pytest.fixture
def seed():
    import database
    from sample_data import samples

    row = next(samples())
    with database.SessionLocal() as db:
        database.update_cluster_data(db, row)
    return row
