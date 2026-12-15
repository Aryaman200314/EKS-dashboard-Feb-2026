# EKS dashboard modernization report

> This is the historical implementation report. The [independent production review](PRODUCTION_READINESS.md) supersedes its test counts, database compatibility assessment and release decision.

13 December 2026 · local branch `modernization/eks-dashboard` · baseline `ae282b1`

**Decision.** Suitable for a local demo and an isolated staging evaluation. Production approval is pending. No live AWS calls, customer database access, production changes, infrastructure provisioning or remote pushes were performed. Existing untracked `infra/rds/` work remains untouched.

## 1. Original application

The FastAPI application collected Amazon EKS clusters across accounts and regions. SQLAlchemy stored a cluster registry and four kinds of child records in SQLite. Jinja pages presented aggregate charts, cluster filters and eight detail sections. Additional HTTP endpoints retrieved workloads, CloudWatch data and initiated managed node group upgrades. WebSockets provided live logs and events. The repository had no application README or project test suite. The supplied RDS material describes a separate development proposal.

## 2–3. Audit and resolutions

| Priority | Finding | Resolution and evidence |
|---|---|---|
| Critical | Failed, partial or empty AWS discovery could cascade-delete cached inventory. | Removed automatic deletion. Empty and partial scan tests retain snapshots. Missing sections are flagged, and failed database writes roll back. Retired clusters require deliberate reconciliation. |
| Critical | Session middleware used a default secret and did not enforce sign-in or protect mutations and streams. | Common authentication boundary, read and admin roles, origin checks, explicit AWS targets, optional upgrades and validated payloads. Tests cover denied calls, rotated credentials, missing config, stale groups and WebSocket permissions. |
| Critical | Whole Kubernetes resources could expose Secret data, ConfigMaps, annotations or container environment values. | Request metadata-only where appropriate. Project known inventory fields before storage and before returning old snapshots. Regression tests cover both directions. Previously stored values may remain in older caches or backups. |
| High | Synchronous AWS calls blocked the event loop. Duplicate refresh requests could start before the lock was acquired. | Reserve a single job before yielding. Run SDK and database operations off the event loop. Report progress and partial failures. The concurrency test keeps health checks responsive while a simulated collection is stalled. |
| High | Role validation cached denials as successes and redundant calls repeatedly assumed roles, described clusters and listed nodes. | Cache only successful short-lived credentials. Refresh near expiry. Discover names once, describe each target once, reuse inventory for node classification. Explicitly close SDK clients, watchers, pools and temporary certificates. |
| High | Access mode and certificate data were lost, cached detail rendering required live credentials, and Fargate status was assumed active. | Persist access metadata and CA using existing columns, read details offline and fetch actual profile status. |
| Medium | A lexicographic version cutoff, stale calendar, mismatched logging identifiers and reversed CloudWatch order distorted the UI. | Use dated lifecycle states and an explicit unknown state, canonical log types, paginated metrics, newest non-null sample and correct percentile statistics. Lifecycle is a support heuristic. |
| Medium | A removed chart still received updates, mobile overflow hid content, and local timestamps reported success before jobs completed. | Local SVG charts, responsive navigation, confirmed refresh results, persisted query filters and snapshot timestamps. Verified in a real browser. |

## 4. Architecture

| Before | After |
|---|---|
| Entry module created tables at import, duplicated request sessions and started unmanaged background work. | FastAPI lifespan handles initialization, timer and shutdown. SQLAlchemy sessions are scoped to individual operations. |
| Single large AWS module handled credentials, all resource types, metrics and aggregation. | Separate modules for configuration, authorization, AWS collection, Kubernetes, inventory projection, metrics, streams, refresh coordination, lifecycle rules and persistence. |
| Template-specific inline scripts, external chart, icon, font and logo dependencies. | Shared templates and local CSS, SVG and plain JavaScript. No frontend runtime downloads or build toolchain. |
| All database columns loaded on summary reads. | A single narrow summary query, bounded cluster relationship reads and separate workload fetch on demand. |

The [architecture diagram and operating guide](../README.md#architecture) explain the single-process design. SQLite and one refresh writer fit the current deployment. Multi-worker execution would require cross-process coordination.

## 5–6. Interface and product changes

The overview combines five headline measures, clickable distribution and health charts, and an inventory. Users can search by name, account, region or version, sort, filter by six facets and share the current URL. A toggle switches distribution between regions and accounts. The dashboard supports light and dark appearances, keyboard controls, dialog dismissal and mobile navigation. The detail view keeps Overview, Access, Compute, Add-ons, Resources, Observability, Control plane and Insights. The two workload views share a request. Metric samples and sanitized resource fields are inspectable. The admin confirmation names the affected AWS target. Demo mode is available without external integrations.

## 7. Measured comparison

| Measurement | Before | After |
|---|---:|---:|
| Median SQLite fleet summary read | 172.84 ms | 2.60 ms |
| Peak traced Python allocations during one summary read | 47,752.5 KiB | 88.7 KiB |
| Workload blobs retrieved for a 120-cluster summary | 120 | 0 |
| Document width on a 390 px phone | 464 px | 390 px |
| Overview sizes with the reproduced uncaught chart exception | 3 of 3 | 0 of 3 |
| Repository application test cases | 0 | 54 |
| Warnings from the same two characterization tests | 4 | 0 |

The summary median fell about 98.5%. The [benchmark](../benchmark.py) used the same machine, CPython 3.13.17 and in-memory SQLite, one warm-up and nine reads with fresh sessions. Each of 120 rows contained 312 synthetic pod records. A separate read used tracemalloc. Baseline times ranged from 135.29 to 231.74 ms. Final times ranged from 2.36 to 2.99 ms. This measures summary retrieval and Python allocation peaks only. Network, rendered page latency, process RSS, cloud cost and production throughput were not measured.

## 8. Data integrity and compatibility

The five-table schema and composite key remain unchanged. SQLite connections enable foreign keys. Connection options are dialect-aware. An original synthetic SQLite file was reopened read-only and returned 24 clusters and the expected 26 pods for the selected cluster. No migration or destructive reconciliation was executed. PostgreSQL requires its own tested driver, migration plan and isolated validation before use.

Existing main HTTP paths and WebSocket paths remain available. Clients must now authenticate and meet origin requirements. Refresh acceptance uses 202. Workload responses intentionally omit raw object payloads and derived topology maps. Old access metadata may remain unknown until refreshed. All authenticated roles see all stored accounts. Older cache files warrant restricted access and a retention review.

## 9–10. Dependencies and code quality

| Package | Original | Locked |
|---|---|---|
| FastAPI | 0.115.12 | 0.168.0 |
| Starlette | 0.46.2 | 1.10.0 |
| Uvicorn | 0.34.3 | 0.56.0 |
| SQLAlchemy | 2.0.41 | 2.0.59 |
| boto3 and botocore | 1.38.33 | 1.44.23 |
| Kubernetes client | 33.1.0 | 37.0.3 |
| python-dotenv | 1.1.0 | 1.2.4 |
| Jinja2 | 3.1.6 | 3.1.6 |

Separated runtime and development inputs and exact pins. Removed duplicate Uvicorn entries and unused SAML, XML security, cookie-session and scheduler dependencies from the runtime. Replaced the scheduler with a lifespan task. The SAML configuration was inactive in the original routing. Modernized SQLAlchemy declarations and UTC time handling. Added Ruff settings and reusable tables, accessible dialogs, shared formatting, provider error handling and explicit resource cleanup. The SDK tests exposed a client cleanup assumption that ordinary mocks missed. The corrected code explicitly closes clients on success and failure.

## 11. Verification

Original unittest and pytest discovery each found no tests. Two new characterization tests passed before business changes. Baseline Uvicorn lifespan was disabled to avoid involuntary AWS collection. The final run exercised the actual startup and shutdown behavior.

| Suite | Passed | Failed | Skipped | Blocked |
|---|---:|---:|---:|---:|
| API, permissions, refresh and WebSockets | 30 | 0 | 0 | 0 |
| Browser journeys and accessibility | 6 | 0 | 0 | 0 |
| SDK collection and privacy | 7 | 0 | 0 | 0 |
| Original behavior contracts | 2 | 0 | 0 | 0 |
| Persistence, lifecycle, metrics and Kubernetes | 9 | 0 | 0 | 0 |
| **Total** | **54** | **0** | **0** | **0** |

The complete suite passed in 26.42 seconds with screenshot capture and again in 21.64 seconds after cleanup. Playwright used Chrome 158 on Windows with loopback Uvicorn and temporary databases. Scenarios included successful navigation, empty searches, pagination, reload, namespace selection, keyboard access, a delayed 502 followed by retry, deduplicated loads, mocked CloudWatch samples, cancellation and confirmation of a simulated upgrade, and polling refresh completion. Axe 4.11.1 found no violations for the selected WCAG A/AA rules on the light overview, dark overview, detail overview and resources view after fixes. Manual assistive-technology review remains outstanding.

Ruff lint and format checks, Python bytecode compilation, Node syntax checks, a fresh virtual environment install, pip check, Git whitespace review and Linux x86-64 wheel resolution passed. pip-audit returned no known vulnerabilities for the applicable pinned runtime and development packages on this machine. Both Compose and CI YAML parsed. The manually launched offline server returned 200 for both probes, the overview, inventory, detail page and workload endpoint.

The automated total excludes external release checks. Docker and hosted CI did not run here. Real AWS, Kubernetes, IAM policies, production databases, proxy TLS, enterprise identity, restore drills and real upgrade behavior were outside the isolated environment. Browser coverage was Chromium only.

## 12. Screenshot evidence

The original layouts were recaptured with the same synthetic fleet and a neutral EKS Dashboard label.

| Viewport | Original overview | Revised overview | Revised detail |
|---|---|---|---|
| Desktop 1440 × 960 | [Before](screenshots/before-desktop.png) | [After](screenshots/after-desktop.png) | [Detail](screenshots/detail-desktop.png) |
| Tablet 820 × 1024 | [Before](screenshots/before-tablet.png) | [After](screenshots/after-tablet.png) | [Detail](screenshots/detail-tablet.png) |
| Phone 390 × 844 | [Before](screenshots/before-mobile.png) | [After](screenshots/after-mobile.png) | [Detail](screenshots/detail-mobile.png) |

## 13. Operations

Added a two-stage, unprivileged Python container with a restricted build context, a loopback-only Compose demo, environment template, liveness and readiness probes, graceful shutdown and a GitHub Actions workflow for static checks, browser QA and a Docker smoke test. The initial pass did not run the container. The later review located Docker and Compose, with the local Linux engine unavailable. No deployment was attempted.

## 14. File inventory

- Modified `.gitignore`, `app.py`, `aws_data_fetcher.py`, `data_updater.py`, `database.py`, `requirements.txt`, `static/css/style.css` and `templates/{base,cluster_detail,dashboard,error}.html`.
- Added `access.py`, `config.py`, `fleet.py`, `kube.py`, `metrics.py`, `sample_data.py`, `streams.py`, `workloads.py`, `benchmark.py`, `static/{dashboard.js,detail.js,mark.svg}` and `templates/{records,ui}.html`.
- Added `tests/conftest.py`, `tests/test_{api,browser,collection,contract,data}.py`, `pyproject.toml`, `requirements.in`, `requirements-dev.in`, `requirements-dev.txt`, `.env.example`, `.dockerignore`, `Dockerfile`, `compose.yaml`, `.github/workflows/checks.yml`, `README.md`, `MODERNIZATION_PROGRESS.md`, this report and nine screenshots.
- Replaced `templates/clusters.html` and the nine `templates/_cluster_*.html` files with shared views. Removed the unused `templates/logged_out.html`.
- Preserved all 11,070 inherited virtual environment files in Git. They are excluded from lint, test discovery and image context. Remove them in a dedicated repository hygiene change after verifying no local dependency on their contents.

## 15–19. Startup, release limits, next work and rollback

Run the [offline setup](../README.md#run-the-offline-demo) with Python 3.13. For an installed Windows checkout, set `$env:DASHBOARD_DEMO="true"` and run `.\.venv\Scripts\python.exe app.py`. Visit [localhost](http://127.0.0.1:8000/).

Before a production release, run the container workflow, validate TLS and operator identity, use an approved staging account for role assumption, private endpoints, metrics and watches, and test restore from a protected backup. Review the support calendar and existing cache retention. Keep upgrades off until change controls and live preconditions have been validated. For larger fleets, measure HTML size and workload memory before adding server pagination. Multiple replicas require external coordination.

For rollback, stop collection, preserve the current cache and restore the previous application and dependency set against a separate verified backup. Isolate the original service because of its startup deletion behavior. There is no schema downgrade. An AWS update already accepted by the provider requires a separate operational response. See the [runbook](../README.md#deployment-backup-and-rollback).
