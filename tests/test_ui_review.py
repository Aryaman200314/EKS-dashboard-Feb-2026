"""Regression checks for inventory and cluster workflows across multiple resource types."""

from pathlib import Path

import test_browser as ui
from playwright.sync_api import expect

import database
from workloads import RESOURCES

browser = ui.browser
page = ui.page
server = ui.server

DETAIL = "/clusters/123456789012/us-east-1/payments-prod"


def test_phone_identifies_duplicate_names(page, server, seed):
    with database.SessionLocal() as db:
        database.update_cluster_data(
            db, dict(seed, region="eu-west-1", account_id="123456789013", arn="other")
        )
    page.set_viewport_size({"width": 390, "height": 844})
    page.goto(server + "/clusters?q=payments-prod")
    rows = page.locator("#fleet tbody tr:visible")
    expect(rows).to_have_count(2)
    for row in rows.all():
        for field in ("account", "region", "status", "version"):
            assert row.get_attribute("data-" + field).lower() in row.inner_text().lower()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")


def test_fleet_filters_survive_view_all_and_stale_bookmarks(page, server):
    page.goto(server + "/?region=us-east-1")
    expect(page.locator("#count")).to_have_text("9")
    page.locator(".view").click()
    assert page.locator("#count").inner_text() == "9"
    page.goto(server + "/clusters?account=000000000000")
    assert page.locator("#count").inner_text() == "0"
    page.get_by_text("Clear filters").click()
    expect(page.locator("#count")).to_have_text("24")


def test_keyboard_resource_pagination(page, server):
    page.goto(server + DETAIL + "#resources")
    page.get_by_role("button", name="Next").press("Enter")
    expect(page.locator("#resources-list tbody tr")).to_have_count(11)
    assert page.evaluate("document.activeElement.textContent") == "Previous"


def test_compute_and_pod_filters(page, server):
    data = {
        "nodes": [
            {
                "metadata": {
                    "name": "worker-a",
                    "labels": {
                        "eks.amazonaws.com/nodegroup": "workers",
                        "node.kubernetes.io/instance-type": "m6i.large",
                    },
                }
            },
            {"metadata": {"name": "worker-b", "labels": {"karpenter.sh/nodepool": "db"}}},
        ],
        "pods": [
            {
                "metadata": {"name": "web", "namespace": "production"},
                "spec": {"nodeName": "worker-a"},
                "restarts": 0,
            },
            {
                "metadata": {"name": "api", "namespace": "production"},
                "spec": {"nodeName": "worker-b"},
                "restarts": 1,
            },
        ],
        "services": [
            {
                "metadata": {"name": "app-lb", "namespace": "network"},
                "spec": {
                    "type": "LoadBalancer",
                    "ports": [{"port": 80, "targetPort": 8080, "protocol": "TCP"}],
                },
                "status": {"loadBalancer": {"ingress": [{"hostname": "service.invalid"}]}},
            }
        ],
    }
    page.route("**/api/workloads/**", lambda route: route.fulfill(json=data))
    page.goto(server + DETAIL + "#compute")
    expect(page.locator("#nodes-list tbody tr")).to_have_count(2)
    assert "m6i.large" in page.locator("#nodes-list").inner_text()
    page.get_by_label("Node group or compute").select_option(label="workers")
    expect(page.locator("#nodes-list tbody tr")).to_have_count(1)
    expect(page.locator("#nodes-list")).to_contain_text("worker-a")
    page.locator("[data-tab=resources]").click()
    page.get_by_label("Pod node").select_option("worker-b")
    expect(page.locator("#resources-list tbody tr")).to_have_count(1)
    expect(page.locator("#resources-list")).to_contain_text("api")
    page.locator("#resource-search").fill("api")
    page.locator("#kind").select_option("services")
    expect(page.get_by_label("Pod node")).to_be_hidden()
    expect(page.locator("#resources-list")).to_contain_text("service.invalid")
    expect(page.locator("#resources-list")).to_contain_text("80:8080/TCP")
    expect(page.locator("#namespace option")).to_have_count(2)


def test_all_inventory_types_accept_missing_fields_and_keep_zero_false(page, server):
    data = {kind: [{"metadata": {"name": "example-" + kind}}] for kind in RESOURCES}
    data["priority_classes"][0].update(value=0, globalDefault=False)
    data["csi_drivers"][0]["spec"] = {"attachRequired": False, "podInfoOnMount": True}
    data["cron_jobs"][0]["status"] = {"activeCount": 0}
    page.route("**/api/workloads/**", lambda route: route.fulfill(json=data))
    page.goto(server + DETAIL + "#resources")
    for kind in RESOURCES:
        page.locator("#kind").select_option(kind)
        row = page.locator("#resources-list tbody tr")
        expect(row).to_contain_text("example-" + kind)
        if kind == "priority_classes":
            assert row.locator("td").all_inner_texts()[1:3] == ["0", "false"]
        if kind == "csi_drivers":
            assert row.locator("td").all_inner_texts()[1:3] == ["false", "true"]
        if kind == "cron_jobs":
            assert "0" in row.locator("td").all_inner_texts()


def test_stale_data_and_resource_failure_are_distinct(page, server):
    database.flag_failed(("123456789012", "us-east-1", "payments-prod"))
    page.goto(server + DETAIL)
    expect(page.locator("#detail > .warning").first).to_be_visible()
    expect(page.locator("#overview dt", has_text="Health").locator("+ dd")).to_have_text("Unknown")
    data = {
        "stale": True,
        "pods": [{"metadata": {"name": "previous-pod"}}],
        "unavailable": ["nodes"],
    }
    page.route("**/api/workloads/**", lambda route: route.fulfill(json=data))
    page.goto(server + DETAIL + "#resources")
    expect(page.locator("#resources-list .warning")).to_contain_text("previous snapshot")
    expect(page.locator("#resources-list tbody")).to_contain_text("previous-pod")
    page.locator("#kind").select_option("nodes")
    expect(page.locator("#resources-list")).to_contain_text("Collection unavailable")
    expect(page.locator("#namespace")).to_be_hidden()


def test_compressed_tables_remain_keyboard_accessible(page, server):
    page.add_init_script(path=Path(".venv/accessibility/node_modules/axe-core/axe.min.js"))
    page.set_viewport_size({"width": 320, "height": 844})
    page.goto(server + DETAIL + "#compute")
    expect(page.locator("#nodes-list table")).to_be_visible()
    for tab in ("compute", "access", "addons", "resources"):
        page.locator(f"[data-tab={tab}]").click()
        expect(page.locator(f"#{tab} table").first).to_be_visible()
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        failures = page.evaluate("""async () => (await axe.run(document, {
            runOnly:{type:"tag",values:["wcag2a","wcag2aa","wcag21a","wcag21aa","wcag22aa"]}
        })).violations.map(v => [v.id, v.nodes.map(n => n.target)])""")
        assert not failures, (tab, failures)


def test_large_inventory_bounds_rows_and_searches_all_records(server, page):
    with database.SessionLocal.begin() as db:
        db.execute(
            database.ClusterRegistry.__table__.insert(),
            [
                {
                    "name": f"extra-{i:04}",
                    "account_id": "123456789012",
                    "region": "us-east-1",
                    "status": "ACTIVE",
                    "health_issues": [],
                    "version": "1.35",
                }
                for i in range(1200)
            ],
        )
    page.goto(server)
    expect(page.locator("#count")).to_have_text("1224")
    expect(page.locator("#fleet tbody tr")).to_have_count(6)
    page.get_by_role("link", name="View all").click()
    expect(page.locator("#fleet tbody tr")).to_have_count(20)
    page.locator("#search").fill("extra-1199")
    expect(page.locator("#count")).to_have_text("1")
    page.get_by_role("link", name="extra-1199", exact=True).click()
    expect(page.locator("h1")).to_have_text("extra-1199")


def test_inventory_sort_and_page_survive_shared_link(page, server):
    page.goto(server + "/clusters")
    page.locator("[data-sort=name]").click()
    page.locator("[data-sort=version]").click()
    names = page.locator("#fleet tbody th a")
    first_page = names.all_inner_texts()
    assert len(first_page) == 20
    versions = page.locator("#fleet tbody .version").all_inner_texts()
    assert versions == sorted(versions)
    page.locator("#next").click()
    last_page = names.all_inner_texts()
    assert len(last_page) == 4
    bookmark = page.url
    assert "sort=version" in bookmark and "page=2" in bookmark
    page.goto(server)
    page.goto(bookmark)
    expect(names).to_have_text(last_page)
    page.locator("#prev").click()
    expect(names).to_have_text(first_page)
