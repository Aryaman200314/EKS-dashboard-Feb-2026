# EKS Dashboard recommendations

**Hold production rollout.** The [13 December 2026 review](docs/PRODUCTION_READINESS.md) recorded 100 passing local tests, including 16 browser cases. The next step is to package the complete revision and verify it in isolated staging.

Check off each item when the evidence is available. Record the tested commit, image digest, CI run and staging results with the release decision. Keep credentials and sensitive inventory out of those records.

## 1. Before staging

- [ ] **Package the complete application.** The reviewed changes included uncommitted files. Include the Python modules, migration tool, templates, static assets, dependency locks, tests and deployment files together. Keep local databases, credentials, virtual environments and unrelated `infra/rds/` work out of the release.
- [ ] **Verify a clean checkout.** Run [hosted CI](.github/workflows/checks.yml) on that revision. Confirm the [test suite, static checks and benchmark](README.md#development-and-verification) pass. Audit both dependency lockfiles and repeat the checks after upgrades.
- [ ] **Run the container.** The local Docker engine was unavailable during review. Verify the Compose demo and a separate non-demo instance on a running engine. Confirm UID and GID 10001 can write to a disposable volume at `/data`. Check `/healthz`, `/readyz`, graceful shutdown and data persistence across container replacement.

## 2. Before production

Start with **one worker and one replica**, `DASHBOARD_DEMO=false`, `SYNC_INTERVAL_SECONDS=0` and `ENABLE_UPGRADES=false`. Use a private staging environment and an approved read-only AWS role. See [configuration](README.md#configuration-and-real-snapshots).

- [ ] **Confirm who can see each account.** Both Basic logins can read every cached account. If users need account isolation or individual audit trails, integrate organizational sign-in and enforce those permissions before granting access. Test viewer and admin boundaries, credential rotation and revocation of open connections.
- [ ] **Verify the network path.** Test TLS, trusted proxy addresses, forwarded scheme and Host, rate limits and WebSocket origins. Confirm the backend port stays private and unauthorized requests fail.
- [ ] **Compare one manual refresh with AWS and Kubernetes.** Verify role assumption and renewal, private endpoint connectivity, certificate trust and Kubernetes permissions. Compare inventory counts and CloudWatch values with the provider. Exercise pod logs and event streams. Confirm sensitive workload values stay out of storage and API responses.
- [ ] **Test failure and recovery.** Simulate throttling, expired credentials and partial discovery. Check retained rows, per-cluster timestamps, Missing and Stale warnings, and recovery after retry. Verify clients handle HTTP 202, poll refresh status and accept the reduced workload fields. Enable scheduling only after manual refresh succeeds.
- [ ] **Rehearse restore and rollback.** Restore a protected, representative SQLite backup to a separate path. For old per-cluster tables, follow the [offline conversion guide](README.md#legacy-sqlite-conversion). Compare identities, timestamps, workloads and all four child resource types. Record recovery time. Rehearse the [rollback procedure](README.md#deployment-backup-and-rollback) with the previous application isolated from live accounts.
- [ ] **Measure expected load.** Run concurrent browsing, refreshes and live streams. Record latency, memory, database contention and refresh duration against the team's operating targets. Confirm monitoring detects failed refreshes, aging snapshots and unavailable probes.
- [ ] **Review support dates and retained data.** Check [the support calendar in code](fleet.py) against the [AWS release calendar](https://docs.aws.amazon.com/eks/latest/userguide/kubernetes-versions.html). Decide how long to retain retired clusters, out-of-scope accounts and older backups that may contain sensitive data.

## 3. Before enabling optional capabilities

- [ ] **Managed node group upgrades.** Keep write permissions out of read-only roles. Before enabling upgrades, validate approval, operator attribution, live group status checks and failure handling in an authorized test account. Rolling back the dashboard cannot undo an AWS update.
- [ ] **Multiple workers or replicas.** Move refresh coordination and job status out of process first. Demonstrate that only one refresh runs across replicas and that a worker restart leaves accurate job status.
- [ ] **Larger fleets or a database change.** Measure summary transfer size and workload memory before adding server-side pagination. If PostgreSQL is needed, test the driver, migration, backup and rollback in isolation.

## 4. Follow-up improvements

- [ ] Test critical journeys in Firefox and WebKit, then verify keyboard and screen reader use manually. The review covered Chrome and automated accessibility checks.
- [ ] Remove inherited `dashboard/`, `dashboard_env/` and `eks/` virtual environments in a separate cleanup after confirming no workflow depends on them. Verify a fresh installation from the pinned dependencies.
