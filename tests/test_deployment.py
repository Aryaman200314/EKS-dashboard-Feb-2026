"""Run the deployment settings independently of the active test server."""

import runpy
import shlex
from pathlib import Path

from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[1]


def load_settings(monkeypatch, **overrides):
    # Docker applies the image's ENV defaults first, then --env-file, then -e.
    image_env = dict(
        entry.split("=", 1)
        for line in (ROOT / "Dockerfile").read_text(encoding="utf-8").splitlines()
        if line.startswith("ENV ")
        for entry in shlex.split(line)[1:]
    )
    example = dotenv_values(ROOT / ".env.example", interpolate=False)
    for name, value in (image_env | example | overrides).items():
        monkeypatch.setenv(name, value)
    return runpy.run_path(str(ROOT / "config.py"))


def test_example_keeps_container_database_in_writable_data_directory(monkeypatch):
    settings = load_settings(monkeypatch, DASHBOARD_DEMO="false")
    assert settings["DATABASE_URL"] == "sqlite:////data/eks_dashboard.db"
    assert not settings["UPGRADES"]
    assert not settings["ROLES"]
    assert settings["SYNC_SECONDS"] == 0


def test_example_demo_is_isolated_even_with_other_settings_present(monkeypatch):
    settings = load_settings(
        monkeypatch,
        DATABASE_URL="sqlite:///never-open.db",
        AWS_TARGET_ACCOUNTS_ROLES="arn:aws:iam::123456789012:role/Example",
        ENABLE_UPGRADES="true",
    )
    assert settings["DEMO"]
    assert settings["DATABASE_URL"] == "sqlite://"
    assert not settings["ROLES"]
    assert not settings["UPGRADES"]
