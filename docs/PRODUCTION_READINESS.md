# EKS Dashboard production readiness

**13 December 2026 · Hold production release.** The reviewed local tree passed the offline suite. Proceed to an isolated staging evaluation after assembling a complete, reproducible revision. Leave real upgrades disabled. Container execution, provider access, operational identity and recovery in the target environment remain unverified.

## What was reviewed

I compared the working files with `architecture-chnages` and `origin/improvements` at `ae282b1`, and with the older default branch `master` at `53b4d17`. Of the main Python modules, templates, static assets and runtime requirements, only `database.py` differs between those two starting points. That difference affects whether existing caches can be opened.

`modernization/eks-dashboard` still points at `ae282b1`. The review covers the local modifications, deletions and new files. A checkout of HEAD alone omits the modernization. The diff against the branch point contains 22 tracked paths. The 47 new paths outside the existing infrastructure work include required modules, templates, scripts, tests and the CI workflow. Include those files when preparing the release and verify a clean checkout. Keep unrelated `infra/rds/` work separate. I left Git history, the index, user databases and cloud resources untouched.

The original FastAPI service mixed discovery, live provider calls and snapshot presentation. The revised application separates access checks, refresh coordination, cloud clients, workload projection, persistence and rendering. It retains the main HTTP and WebSocket paths. Credentials, request headers, asynchronous refresh responses and the reduced workload fields affect clients. See the [interface and operational guide](../README.md#http-and-websocket-interface).

## Findings and local fixes

| Priority | Reproduced failure or gap | Change and evidence |
|---|---|---|
| High | Opening a populated `master` database returned zero rows for all four child types. Adding another cluster failed on the required legacy `table_name` column. | Startup rejects that schema before creating tables. [Offline conversion](../README.md#legacy-sqlite-conversion) into a new file restored node groups, add-ons, Fargate profiles and access entries. Both historical writers were exercised on synthetic databases. New inserts succeeded and the source hash was unchanged. |
| High | Missing clusters could look active. A retry could append duplicate children to an unavailable section. A failed refresh left a previously open page offering an upgrade. | Preserve the old rows and timestamps, mark absent or unverified snapshots Missing or Stale, report unknown health, skip unavailable sections and block stale upgrades. Chrome confirmed failure and recovery on the open Compute tab. Unconfigured accounts and regions retain their last recorded state. |
| High | Cached node group status did not cover a provider state change between display and submission. | Recheck live group status before submitting. Deleted, busy or non-active groups return HTTP 409. Tests verify no update on a refused group. No real update was submitted. |
| High | The example environment could direct the non-root container to an unwritable database path. | Preserve the image default under `/data`, use UID and GID 10001, and add a disposable non-demo CI check alongside the Compose demo. Configuration and native startup passed. Container runtime remains unverified. |
| High | Some CloudWatch requests used the wrong statistic, name, namespace or dimension. Incomplete values could appear authoritative. | Corrected query construction and display units, rejected malformed or incomplete series and removed unsupported watch-cache and cluster-only pod restart queries. Pod restart counts remain in the snapshot inventory. Checked against the [EKS metrics reference](https://docs.aws.amazon.com/eks/latest/userguide/cloudwatch.html) and [enhanced Container Insights reference](https://docs.aws.amazon.com/AmazonCloudWatch/latest/monitoring/Container-Insights-metrics-enhanced-EKS.html). Live publication still needs verification. |
| High | A slow role assumption blocked unrelated accounts. Invalidated credentials could return to the cache. Repeated Kubernetes continuation tokens could stall a refresh. | Per-role renewal locks, invalidation checks and repeated-token detection. Tested concurrent expiry and invalidation, metadata projection, pagination and all 20 inventory types through installed SDKs with synthetic transport. |
| Medium | Small screens obscured duplicate cluster identities. Old bookmarks broadened filters. Reopening the same sorted page could replace two of four displayed clusters. Compute and pod filters, resource status and keyboard navigation had gaps. | Restored account and region context, filters and selected resource fields. Invalid saved filters yield an empty state. Equal values use the same name, account and region order across sessions. Chrome and axe checked narrow tables and keyboard interactions. |
| Medium | A 1,200-cluster overview built 1,200 table rows for a six-row page. | Send compact summaries and render only the current page. The regression test searches 1,224 records, checks both page sizes and opens the last matching record. |

## Verification

All 54 pre-review tests passed before the new cases were added. The final Windows run used CPython 3.13.17, Chrome 158, Playwright, Uvicorn on loopback and isolated SQLite databases. **100 passed in 38.64 seconds, zero failures or skips.** The suite includes 46 additional cases.

| Test area | Passed |
|---|---:|
| HTTP, permissions, refresh, upgrades and WebSockets | 32 |
| Browser workflows and accessibility | 16 |
| Collection and provider contracts | 31 |
| Historical application contracts | 2 |
| Persistence, lifecycle, recovery and review regressions | 17 |
| Deployment settings | 2 |

- Chrome exercised overview, inventory, saved filters, sorting, paging, duplicate names, tabs, resource drill-down, dark mode, failed requests, retry, refresh and simulated upgrade cancellation and confirmation. Desktop, tablet and phone sizes were 1440, 820 and 390 pixels wide. Additional checks covered 320 pixels. Axe found no violations under the selected WCAG A/AA tags on the tested views. Human assistive-technology review remains open.
- Both authenticated feeds delivered split HTTP chunks through the installed Kubernetes watch implementation and closed correctly. Provider responses and credentials were synthetic. These checks cover serialization and access handling, with no live IAM, DNS, network or cluster validation.
- A separate SQLite backup with an active WAL restored into a new path. Integrity and foreign key checks passed. All five table counts matched, as did 24 cluster identities, versions and pod sets. Synthetic migration tests also cover multi-region names, incomplete inputs and refusal to overwrite an existing file.
- Six local demo requests returned HTTP 200, covering health, readiness, overview, inventory, detail and workloads. Chrome reopened the running demo, found `payments-prod` and displayed 15 resource rows without page errors. An older running process briefly returned HTTP 500 after the template changed. Restarting with matching server code resolved it. Deploy templates, assets and code together.
- Ruff lint and formatting, Python compilation, both JavaScript syntax checks, pip dependency consistency, diff whitespace and Compose validation passed. The locked package audit reported no known vulnerabilities for the applicable pins. Linux x86-64 wheel resolution and a local production-dependency-only startup check passed. The Docker CLI was available, but the Desktop Linux engine pipe was absent. No engine was started.
- The application and documentation use EKS Dashboard. A case-insensitive search of tracked and untracked, non-ignored project text and filenames returned no matches for the previous name.

## Measurements

| Workload | Before | After |
|---|---:|---:|
| SQLite summary query, 120 clusters with 312 synthetic pods each | 131.78 ms | 2.32 ms |
| Overview HTML, 1,200 clusters | 1,689,526 bytes | 375,764 bytes |
| Loopback overview response, 1,200 clusters | 156.92 ms | 40.63 ms |
| Chrome DOMContentLoaded, 1,200 clusters | 357.9 ms | 71.7 ms |
| Overview table rows in the DOM | 1,200 | 6 |

The first comparison used the actual `ae282b1` summary implementation and the revised code with identical in-memory data and the same installed ORM. Each median excludes one warm-up and includes nine reads. A separate `python benchmark.py` run measured 3.41 ms and 92.2 KiB of peak traced Python allocations. The remaining comparisons isolate the rendering change during this review, using 24 demo records plus 1,176 synthetic records. Medians use five loopback reads or three Chrome navigations after warm-up. These measurements do not predict multi-user latency, cloud collection time or total process memory.

[Desktop overview](screenshots/after-desktop.png) · [Tablet overview](screenshots/after-tablet.png) · [Mobile overview](screenshots/after-mobile.png) · [Mobile detail](screenshots/detail-mobile.png) · [Earlier architecture, dependency changes, screenshots and file inventory](MODERNIZATION_REPORT.md)

## Release gates

1. **Package and run the exact revision.** Include `migrate_legacy.py`, the new deployment, provider, readiness and UI tests, plus the files in the original inventory. Run hosted CI from a clean checkout. Build and start the image as its runtime user. Verify writable persistent storage, restart, health checks, signal handling and rollback. Keep the 11,070 inherited environment files out of the image.
2. **Verify one authorized staging account first.** Check role assumption, private endpoints, certificate trust, Kubernetes permissions, actual CloudWatch dimensions and values, feeds, throttling, partial refresh and credential renewal. Compare displayed counts with the provider. Verify operating procedures before enabling any write permission.
3. **Approve the access model.** Both shared Basic logins can read all stored accounts. Validate private routing, TLS, trusted proxy settings, WebSocket origins, rate limits and secret rotation. Require individual identity and audit controls wherever access must be attributable or scoped.
4. **Test scale and recovery.** Use one worker and replica while refresh ownership and credentials are process-local. Measure concurrent streams, refresh duration, memory and database contention at expected volumes. Summary transfer and filtering still grow with fleet size. Check the static [support calendar](https://docs.aws.amazon.com/eks/latest/userguide/kubernetes-versions.html) at release. Exercise a protected representative backup, including retention of older sensitive fields, and record recovery time.

Follow the [local setup](../README.md#run-the-offline-demo) and [verification commands](../README.md#development-and-verification) to reproduce the checks. For rollback, stop collection, preserve the current database and restore the original application and dependencies against a separate verified backup of its own schema. Isolate older code from live accounts because discovery can remove records. An accepted AWS operation requires its own operational response. See the [rollback runbook](../README.md#deployment-backup-and-rollback).
