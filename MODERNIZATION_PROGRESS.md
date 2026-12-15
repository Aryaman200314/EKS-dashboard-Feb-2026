# EKS dashboard modernization

Branch `modernization/eks-dashboard` from `ae282b1`. Preserve untracked infra/rds and all existing data. No live AWS services, deployment, or pushes.

- [x] Inventory code, Git history, configuration and dependencies. No AGENTS.md instructions or test suites found. Baseline unittest and pytest both discovered 0 tests. Linux virtual environments are tracked. Windows Python 3.13 with project-local packages works.
- [x] Prioritize destructive reconciliation on partial discovery, unguarded writes and streams, sensitive Kubernetes data, blocking I/O, stale lifecycle logic, large queries, broken charts and refresh feedback.
- [x] Characterize stored data and API contracts, run isolated baseline and record browser views and repeated timings.
- [x] Harden collection, data access, authentication, refresh coordination and error handling.
- [x] Redesign overview, cluster inventory, drill-down, resources and monitoring.
- [x] Lock dependencies, automate QA and add deployment, operation and recovery guides.
- [x] Review diff, run full checks, compare results and document residual risks.

Baseline with 24 synthetic clusters, uvicorn lifespan off to prevent real collection. Two new contracts passed with four deprecation warnings. Chrome reproduced chart exception on all three sizes and 464px page at 390px viewport. 120 SQLite rows × 312 pods, warm nine-read median 172.84 ms, traced peak 47,752.5 KiB.

Initial modernization run on Windows, CPython 3.13.17, Chrome 158 and temporary SQLite files. All 54 tests passed, including 6 browser cases. No failures, skips or blocked cases in the suite. Warm summary median 2.60 ms, peak 88.7 KiB. The original synthetic DB opened read-only with all 24 clusters. Lint, formatting, compilation, JS syntax, pip check, both package audits and Linux wheel resolution passed.

Remaining release gates are Docker and hosted CI execution, approved AWS and Kubernetes staging verification, authentication and TLS review, and operational restore testing. No paid resources, live database, deployment or remote Git changes. See [the report](docs/MODERNIZATION_REPORT.md) for details and evidence.


## Independent release review

- [x] Compare the working tree with the branch point and the older default branch using synthetic databases.
- [x] Exercise refreshed snapshots, provider adapters, operator controls, mobile navigation, keyboard access and large fleets. Add regression coverage and correct the verified failures.
- [x] Recheck local tooling, dependency consistency, Compose configuration and application startup. All 100 tests passed, including 16 browser cases. Synthetic WAL backup and separate recovery succeeded. See the [readiness report](docs/PRODUCTION_READINESS.md).
- [ ] Validate the packaged revision in hosted CI and on a running container engine. Complete isolated provider, access, backup and load tests before production.
