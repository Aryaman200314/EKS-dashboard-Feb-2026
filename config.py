"""Load deployment settings once. Demo mode always uses an isolated in-memory DB."""

import os
import re
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent
load_dotenv(ROOT / ".env")


def flag(name):
    value = os.getenv(name, "false").lower()
    if value not in {"true", "false", "1", "0"}:
        raise ValueError(f"Invalid boolean for {name}")
    return value in {"true", "1"}


DEMO = flag("DASHBOARD_DEMO")
DATABASE_URL = "sqlite://" if DEMO else os.getenv("DATABASE_URL", "sqlite:///./eks_dashboard.db")
ADMIN = os.getenv("DASHBOARD_ADMIN_PASSWORD", "")
VIEWER = os.getenv("DASHBOARD_VIEWER_PASSWORD", "")
UPGRADES = flag("ENABLE_UPGRADES") and not DEMO
SYNC_SECONDS = int(os.getenv("SYNC_INTERVAL_SECONDS", "3600"))
if SYNC_SECONDS and not 60 <= SYNC_SECONDS <= 86400:
    raise ValueError("Set SYNC_INTERVAL_SECONDS to zero or 60–86400")
if not DEMO and (
    any(0 < len(value) < 16 for value in [ADMIN, VIEWER]) or (ADMIN and ADMIN == VIEWER)
):
    raise ValueError("Use distinct dashboard passwords of at least 16 characters")

ACCOUNT_PATTERN = r"^[0-9]{12}$"
REGION_PATTERN = r"^[a-z]{2}(?:-[a-z0-9]+){1,3}-[0-9]+$"
NAME_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9_-]{0,99}$"
ROLE_PATTERN = r"arn:aws(?:-[a-z-]+)?:iam::([0-9]{12}):role/[A-Za-z0-9_+=,.@/-]+"


def parse_roles(value):
    roles = {}
    for arn in filter(None, map(str.strip, value.split(","))):
        match = re.fullmatch(ROLE_PATTERN, arn)
        if not match or match[1] in roles:
            raise ValueError("Configure one valid IAM role ARN per account")
        roles[match[1]] = arn
    return roles


ROLES = {} if DEMO else parse_roles(os.getenv("AWS_TARGET_ACCOUNTS_ROLES", ""))
REGIONS = tuple(
    dict.fromkeys(
        filter(
            None,
            map(
                str.strip,
                os.getenv("AWS_REGIONS", os.getenv("AWS_DEFAULT_REGION", "us-east-1")).split(","),
            ),
        )
    )
)
if ROLES and (not REGIONS or not all(re.fullmatch(REGION_PATTERN, r) for r in REGIONS)):
    raise ValueError("Configure valid AWS_REGIONS")
