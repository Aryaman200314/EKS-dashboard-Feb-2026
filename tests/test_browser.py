"""Real Uvicorn + Chromium. Uses only a temporary SQLite file and mocked providers."""

import os
import socket
import threading
import time
from contextlib import nullcontext
from pathlib import Path
from unittest.mock import Mock

import pytest
import uvicorn
from playwright.sync_api import expect, sync_playwright

import app
import aws_data_fetcher as aws
import config
import database
from sample_data import samples


@pytest.fixture
def server(monkeypatch):
    if not config.ROLES:
        monkeypatch.setattr(config, "DEMO", True)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        url = f"http://127.0.0.1:{sock.getsockname()[1]}"
        instance = uvicorn.Server(uvicorn.Config(app.app, log_level="warning", ws="wsproto"))
        thread = threading.Thread(target=instance.run, kwargs={"sockets": [sock]}, daemon=True)
        thread.start()
        try:
            for _ in range(200):
                if instance.started:
                    break
                time.sleep(0.05)
            assert instance.started
            yield url
        finally:
            instance.should_exit = True
            thread.join(10)
            assert not thread.is_alive()


@pytest.fixture(scope="module")
def browser():
    with sync_playwright() as playwright:
        chrome = playwright.chromium.launch(channel=os.getenv("BROWSER_CHANNEL") or None)
        yield chrome
        chrome.close()


@pytest.fixture
def page(browser, request):
    errors = []
    expected_502 = request.node.name == "test_slow_failed_retry"
    page = browser.new_page(http_credentials={"username": "admin", "password": config.ADMIN})
    page.on(
        "response",
        lambda response: (
            errors.append(response.status)
            if response.status >= 400
            and response.status != 401
            and not (expected_502 and response.status == 502)
            else None
        ),
    )
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    page.on(
        "console",
        lambda msg: (
            errors.append(msg.text)
            if msg.type == "error"
            and not (expected_502 and "502" in msg.text and "Failed to load resource" in msg.text)
            else None
        ),
    )
    yield page
    page.close()
    assert not errors


def fits(page):
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")


def capture(page, name):
    if os.getenv("CAPTURE_DEMO") == "1":
        page.screenshot(path=f"docs/screenshots/{name}.png")


@pytest.mark.parametrize(
    ("size", "width", "height"),
    [("desktop", 1440, 960), ("tablet", 820, 1024), ("mobile", 390, 844)],
)
def test_responsive_journey(page, server, size, width, height):
    page.set_viewport_size({"width": width, "height": height})
    page.goto(server)
    expect(page).to_have_title("Fleet overview · EKS Dashboard")
    expect(page.locator(".brand")).to_have_text("EKS Dashboard")
    expect(page.locator("#count")).to_have_text("24")
    fits(page)
    capture(page, "after-" + size)
    page.locator("[data-split=account]").click()
    expect(page.locator("#account-chart")).to_be_visible()
    page.locator(".stats a").nth(1).click()
    expect(page.locator("#count")).to_have_text("3")
    page.reload()
    expect(page.locator("#count")).to_have_text("3")
    page.get_by_role("button", name="Reset").click()
    page.locator("#search").fill("nonexistent")
    expect(page.locator("#no-results")).to_be_visible()
    page.get_by_text("Clear filters").click()
    page.locator("#next").click()
    expect(page.locator("#range")).to_contain_text("21–24")
    page.locator("#search").fill("payments")
    expect(page.locator("#count")).to_have_text("1")
    page.get_by_role("link", name="payments-prod", exact=True).click()
    expect(page.get_by_role("heading", name="Cluster configuration")).to_be_visible()
    fits(page)
    capture(page, "detail-" + size)
    for tab in (
        "access",
        "compute",
        "addons",
        "observability",
        "control-plane-logs",
        "insights",
        "resources",
    ):
        page.locator("[data-tab=" + tab + "]").click()
        expect(page.locator("#" + tab)).to_be_visible()
        if tab == "compute":
            expect(page.locator("#nodes-list").get_by_text("worker-01")).to_be_visible()
            expect(page.get_by_text("general-purpose")).to_be_visible()
        fits(page)
    expect(page.locator("#resources-list tbody tr")).to_have_count(15)
    page.get_by_text("Next", exact=True).click()
    expect(page.locator("#resources-list tbody tr")).to_have_count(11)
    page.locator("#namespace").select_option("platform")
    expect(page.locator("#resources-list tbody tr")).to_have_count(13)
    page.locator("#resource-search").fill("00")
    page.locator("#resources-list .link").first.press("Enter")
    expect(page.locator("dialog[open]")).to_contain_text("platform")
    page.keyboard.press("Escape")
    expect(page.locator("dialog[open]")).to_have_count(0)
    page.reload()
    expect(page.locator("#resources")).to_be_visible()
    page.locator(".theme").click()
    page.reload()
    expect(page.locator("html")).to_have_class("dark")


def test_slow_failed_retry(page, server):
    attempts = []

    def intercept(route):
        attempts.append(1)
        if len(attempts) == 1:
            time.sleep(0.2)
            route.fulfill(status=502, json={"error": "Collection failed"})
        else:
            route.continue_()

    page.route("**/api/workloads/**", intercept)
    page.goto(server + "/clusters/123456789012/us-east-1/payments-prod#resources")
    expect(page.locator("#resources-list")).to_contain_text("Collection failed")
    page.get_by_text("Retry").click()
    expect(page.locator("#resources-list tbody tr")).to_have_count(15)
    page.locator("[data-tab=compute]").click()
    expect(page.locator("#nodes-list").get_by_text("worker-01")).to_be_visible()
    assert len(attempts) == 2


def test_accessibility(page, server):
    path = Path(".venv/accessibility/node_modules/axe-core/axe.min.js")
    page.add_init_script(path=path)
    page.goto(server)
    for step in ("overview", "dark", "detail", "resources"):
        if step == "dark":
            page.locator(".theme").click()
        if step == "detail":
            page.locator(".theme").click()
            page.get_by_role("link", name="analytics-prod", exact=True).click()
        if step == "resources":
            page.locator("[data-tab=resources]").click()
            expect(page.locator("#resources-list tbody tr")).to_have_count(15)
        page.wait_for_load_state("load")
        expect(page.locator(".theme")).to_have_css("display", "flex")
        results = page.evaluate("""async () => (await axe.run(document,{
            runOnly:{type:"tag",values:["wcag2a","wcag2aa","wcag21a","wcag21aa","wcag22aa"]}
        })).violations.map(v => [v.id, v.nodes.slice(0,3).map(n => [n.target,n.failureSummary])])""")
        if results:
            pytest.fail(f"{step}: {results}")


@pytest.fixture
def operations(monkeypatch):
    seed = next(samples())
    with database.SessionLocal() as db:
        database.update_cluster_data(db, seed)
    upgrade = Mock(return_value={"message": "Submitted", "updateId": "synthetic"})
    monkeypatch.setattr(config, "ROLES", {seed["account_id"]: "example"})
    monkeypatch.setattr(config, "UPGRADES", True)
    monkeypatch.setattr(aws, "upgrade_nodegroup_version", upgrade)
    monkeypatch.setattr(aws, "get_single_cluster_details", lambda *args: seed)
    monkeypatch.setattr(aws, "aws_client", lambda *args: nullcontext(Mock()))
    monkeypatch.setattr(
        app,
        "fetch_series",
        lambda *args: {
            "node_cpu": {
                "timestamps": ["2026-12-12T10:00:00Z", "2026-12-12T11:00:00Z"],
                "values": [4, 8],
            }
        },
    )
    return upgrade


def test_operator_journey(operations, page, server):
    page.goto(server + "/clusters/123456789012/us-east-1/payments-prod")
    page.locator("[data-tab=observability]").click()
    page.locator("article button").click()
    expect(page.locator("dialog[open]")).to_contain_text("10:00")
    page.keyboard.press("Escape")
    page.locator("[data-tab=compute]").click()
    page.locator("[data-upgrade]").click()
    page.get_by_text("Cancel").click()
    operations.assert_not_called()
    page.locator("[data-upgrade]").click()
    page.get_by_text("Start upgrade").click()
    expect(page.locator("#notice")).to_contain_text("synthetic")
    operations.assert_called_once()
    page.locator("#refresh").click()
    expect(page.locator("#notice")).to_contain_text("Refresh complete")


def test_failed_refresh_updates_open_cluster_and_recovers(operations, monkeypatch, page, server):
    snapshot = next(samples())
    fetch = Mock(side_effect=[TimeoutError(), snapshot])
    monkeypatch.setattr(aws, "get_single_cluster_details", fetch)
    page.goto(server + "/clusters/123456789012/us-east-1/payments-prod#compute")
    expect(page.locator("[data-upgrade]")).to_be_visible()
    page.locator("#refresh").click()
    expect(page.locator(".meta")).to_contain_text("Stale")
    expect(page.locator("#notice")).to_contain_text("failed")
    expect(page.locator("[data-upgrade]")).to_have_count(0)
    page.locator("#refresh").click()
    expect(page.locator("#notice")).to_contain_text("Refresh complete")
    expect(page.locator(".meta")).to_contain_text("Active")
    expect(page.locator("[data-upgrade]")).to_be_visible()
    operations.assert_not_called()
