"""Fleet support policy. Calendar snapshot and update procedure in README."""

from collections import Counter
from datetime import UTC, date, datetime, timedelta

# End of extended support, in UTC. Refresh from the Amazon EKS release calendar.
END_DATES = {
    f"1.{minor}": date.fromisoformat(day)
    for minor, day in enumerate(
        (
            "2024-06-04",
            "2024-08-01",
            "2024-10-22",
            "2025-01-22",
            "2025-06-22",
            "2025-07-22",
            "2025-11-01",
            "2026-06-01",
            "2026-11-26",
            "2027-03-23",
            "2027-07-29",
            "2027-12-02",
            "2028-03-27",
            "2028-08-02",
            "2028-12-01",
        ),
        start=23,
    )
}


def support(version, today=None):
    end = END_DATES.get(version)
    today = today or datetime.now(UTC).date()
    if not end:
        return "Unknown"
    if end <= today:
        return "Ended"
    if end <= today + timedelta(days=90):
        return "Ends soon"
    standard_end = end.replace(year=end.year - 1)
    return "Extended" if today >= standard_end else "Standard"


def summarize(rows):
    return {
        "total": len(rows),
        "accounts": Counter(r["account_id"] for r in rows),
        "regions": Counter(r["region"] for r in rows),
        "versions": Counter(r["version"] or "Unknown" for r in rows),
        "health": Counter(r["health_status_summary"] for r in rows),
        "attention": sum(r["upgrade_insight_status"] == "NEEDS_ATTENTION" for r in rows),
        "near": sum(r["support"] == "Ends soon" for r in rows),
        "updated": max((r["last_updated"] for r in rows if r["last_updated"]), default=None),
    }
