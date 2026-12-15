# EKS Dashboard

[Windows quick start in Hindi (Hinglish)](HOW_TO_RUN.md) covers setup, starting and stopping the demo, and common errors.

Inspect an Amazon EKS fleet across AWS accounts and regions. Review health, Kubernetes support, networking, access, compute, add-ons, workloads and CloudWatch metrics. The dashboard serves the most recent local snapshots even when a provider is unavailable.

Use the [recommendations checklist](RECOMMENDATIONS.md) to prepare for staging and production. The [production readiness review](docs/PRODUCTION_READINESS.md) records the release decision and measured results.

![Offline fleet overview](docs/screenshots/after-desktop.png)

## Run the offline demo

Use CPython 3.13. Run commands at the repository root. Ignore the inherited Linux environments in `eks/`, `dashboard/` and `dashboard_env/`. The demo always uses an in-memory database, 24 synthetic clusters and no AWS clients. No login is required in this mode.

**Windows PowerShell**

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
$env:DASHBOARD_DEMO = "true"
.\.venv\Scripts\python.exe app.py
```

If the default Python is newer, use your 3.13 interpreter for the first command. To leave demo mode, stop with Ctrl+C and run `Remove-Item Env:DASHBOARD_DEMO`. Environment variables override `.env`.

**Linux or macOS**

```sh
python3.13 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
DASHBOARD_DEMO=true python app.py
```

Open [the local overview](http://127.0.0.1:8000/). Select **Health issues** to narrow the inventory, open a cluster, then use **Resources** to inspect metadata. The search, sort order, filters and inventory page are reflected in the URL. Cluster sections use URL fragments. Reload reads the snapshot. Refresh, when available to administrators, collects new data.

**Docker Compose** runs only the offline demo and binds the port to loopback.

```sh
docker compose up --build --wait
docker compose down
```

Run the second command after using the application. The container health check uses `/readyz`. The review host had a Docker CLI but could not connect to the Docker Desktop Linux engine. CI includes both demo and isolated non-demo checks.

## Configuration and real snapshots

Copy `.env.example` to a new, untracked `.env` or supply settings through the process environment. The example starts in demo mode. Set `DASHBOARD_DEMO=false` and provide at least one password before using a real database. With no passwords configured, inventory returns 503. The browser prompts for HTTP Basic credentials. Both roles can view the entire local cache.

| Setting | Meaning and default |
|---|---|
| `DASHBOARD_DEMO` | Defaults to false. True forces a separate in-memory fleet with AWS and writes disabled. |
| `DASHBOARD_VIEWER_PASSWORD` | Password for username `viewer`. Blank disables this login. |
| `DASHBOARD_ADMIN_PASSWORD` | Password for username `admin`. Blank disables administrator operations. |
| `DATABASE_URL` | SQLAlchemy URL. Defaults to `sqlite:///./eks_dashboard.db`. Container default is `sqlite:////data/eks_dashboard.db`. |
| `AWS_TARGET_ACCOUNTS_ROLES` | Comma-separated IAM role ARNs. Configure one per account, including the source account if applicable. Empty disables collection. |
| `AWS_REGIONS` | Comma-separated regions, falling back to `AWS_DEFAULT_REGION` or `us-east-1`. |
| `SYNC_INTERVAL_SECONDS` | Default 3600. Values 60 through 86400 collect on startup and periodically. Zero selects manual refresh only, as in the example. |
| `ENABLE_UPGRADES` | Defaults to false. Only an admin may request a managed node group update when enabled. |

Use distinct, random passwords of at least 16 characters. Keep the service private. [HTTP Basic requires an encrypted connection](https://developer.mozilla.org/en-US/docs/Web/HTTP/Guides/Authentication) beyond local development. Terminate TLS at a trusted proxy, preserve Host and the original scheme, support WebSockets, constrain trusted proxy addresses and apply rate limits. Keep the backend port private. Browsers cache Basic credentials. Change secrets and restart to revoke access, including open connections. This is a single-trust-domain service. For per-person identity, account isolation or audited approval, integrate your organizational identity provider before wider rollout. The inherited SAML files are inactive.

For an approved test account, use the standard boto3 credential chain outside the repository. The source identity needs permission to assume the configured roles. Grant least-privilege EKS list and describe operations for clusters, node groups, add-ons, Fargate and access entries, including associated access policies. CloudWatch views use GetMetricData. Kubernetes inventory needs network reachability, EKS authentication and appropriate list permissions. Missing resource permissions can produce partial snapshots. The two live feeds require pod log read or event watch access. Keep upgrade permission out of read-only roles. Validate permissions in an isolated account before enabling writes.

The native [EKS token flow](https://github.com/aws/aws-cli/blob/develop/awscli/customizations/eks/get_token.py) signs an STS request in memory. No AWS CLI subprocess or kubeconfig is needed. Secret and ConfigMap collection requests [metadata-only representations](https://kubernetes.io/docs/reference/using-api/api-concepts/#metadata-only-fetches). A list permission can still be powerful. Omit sensitive permissions where policy requires it.

## Architecture

```mermaid
flowchart LR
    Browser --> Access[HTTP and WebSocket access checks]
    Access --> App[FastAPI and Jinja]
    App --> DB[(SQLAlchemy snapshots)]
    App --> Jobs[One refresh coordinator]
    Timer[Optional timer] --> Jobs
    Jobs --> AWS[STS and EKS collector]
    AWS --> K8s[Kubernetes inventory]
    AWS --> DB
    App --> CW[CloudWatch on demand]
    App --> Streams[Admin watches]
    Streams --> K8s
```

- One Uvicorn process owns the timer, job status and credential cache. A single slot prevents overlapping scheduled and manual refreshes. Shutdown waits for the current cluster. Blocking collection runs off the event loop. Bounded worker pools fetch independent sections and paginated resource types. API workers use short-lived database sessions.
- SQLAlchemy creates missing tables on startup. The existing `cluster_registry` key is name, account and region. Node groups, add-ons, Fargate profiles and access entries are child records. Each successful snapshot commits atomically. Access mode and unavailable-section flags use the existing insights JSON. No schema changes or migrations are required from `ae282b1`.
- Discovery preserves cached clusters. An absent cluster in a complete scan of the configured accounts and regions is **Missing**. An incomplete scan marks unseen records **Stale**, as does a failed individual refresh. Both states preserve the prior timestamp, set health to unknown and block upgrades until a successful refresh. Records outside the configured scope retain their previous status. Compare per-row timestamps before acting. Failed sections can show older data. A failed individual Kubernetes resource list is marked unavailable. The latest snapshot label shows the most recent row timestamp. Other rows may be older.
- Summary queries omit workloads. The client searches and sorts the entire compact summary and renders six overview or twenty inventory rows at once. Compute and Resources share one lazy API request per page. Raw Secret values, ConfigMap data, arbitrary annotations, container environments and raw topology details are excluded. Older database files and backups may still contain sensitive fields. Protect them accordingly.
- The support indicator follows the [EKS release calendar](https://docs.aws.amazon.com/eks/latest/userguide/kubernetes-versions.html) snapshot in `fleet.py`. Extended support starts one year before its end date in the current calendar. Upgrade attention includes extended, ending soon, ended and unknown versions. The 90-day counter includes future extended-support deadlines through day 90. This is a calendar heuristic, independent of cluster upgrade policy and AWS Upgrade Insights. Review the calendar when AWS changes support dates or releases new versions.
- Monitoring displays available series for the last six hours. Select a metric name for the samples. Control plane monitoring uses [AWS/EKS metrics](https://docs.aws.amazon.com/eks/latest/userguide/cloudwatch.html). Some series require [enhanced Container Insights](https://docs.aws.amazon.com/AmazonCloudWatch/latest/monitoring/Container-Insights-metrics-enhanced-EKS.html). Pod restart counts are shown in the Pods inventory when reported. Logging state uses [EKS log types](https://docs.aws.amazon.com/eks/latest/APIReference/API_LogSetup.html).

## HTTP and WebSocket interface

`{key}` below expands to `{account_id}/{region}/{cluster_name}`. GET requests require viewer or admin credentials except for probes. All POST and WebSocket operations require admin credentials plus a matching browser Origin. CLI clients without Origin must send `X-Dashboard-Request: 1`. FastAPI exposes the authenticated schema at `/openapi.json`. The access middleware applies independently of that schema.

| Method and route | Result |
|---|---|
| GET `/healthz`, `/readyz` | Process liveness and database/configuration readiness |
| GET `/`, `/clusters`, `/clusters/{key}` | Overview, inventory and detail HTML |
| GET `/api/workloads/{key}` | Allowlisted inventory by resource type, optional stale and unavailable indicators |
| GET `/api/metrics/{key}`, `/api/control-plane-logs/{key}` | CloudWatch time series with ISO timestamps and values |
| GET `/api/refresh-status` | Most recent job state and progress for this worker |
| POST `/api/refresh-data`, `/api/refresh-cluster/{key}` | 202 with job ID. A concurrent request returns 409. Poll status until complete, partial, failed or interrupted. |
| POST `/api/invalidate-cache`, `/api/validate-roles` | Clear cached credentials or recheck configured role assumption |
| POST `/api/upgrade-nodegroup` | JSON string fields `accountId`, `region`, `clusterName`, `nodegroupName`. Returns the AWS update ID when accepted. Identical requests share a token within one five-minute time bucket. |
| WS `/ws/events/{key}`, `/ws/logs/{key}/{namespace}/{pod_name}` | Kubernetes event JSON or text log lines. Reconnect after idle timeouts. Restrict access to trusted operators. |

Error responses use 401 for a missing or invalid login, 403 for permissions, 404 for unavailable records, 409 for conflicting state, 422 for invalid inputs and 502 or 503 for provider or database failure. The admin upgrade dialog confirms the target. An accepted update is asynchronous. Verify actual completion in AWS.

## Development and verification

Use Python from the activated 3.13 environment and Node.js with npm for the test-only axe dependency. No JavaScript build or external runtime assets are needed.

```sh
python -m pip install -r requirements.txt -r requirements-dev.txt
python -m pip check
python -m playwright install chromium
npm install --prefix .venv/accessibility --ignore-scripts --no-audit --no-fund axe-core@4.11.1
python -m ruff check .
python -m ruff format --check .
node --check static/dashboard.js
node --check static/detail.js
python -m pytest -q
python benchmark.py
```

For Windows use `npm.cmd` if script execution is restricted. With Chrome installed you can set `$env:BROWSER_CHANNEL="chrome"` instead of downloading Chromium. Set `CAPTURE_DEMO=1` to regenerate the after and detail screenshots. Tests override local configuration and use temporary SQLite files, synthetic SDK credentials, stubbed services and localhost. The benchmark measures the median of nine warmed summary queries and Python allocations on a separate traced read.

Use `uv pip compile requirements.in --universal --no-header -o requirements.txt` and then `uv pip compile requirements-dev.in --universal --no-header -o requirements-dev.txt` under Python 3.13 to regenerate the pinned dependency sets. Run pip-audit against both lockfiles from an isolated audit environment before release. Run the suite again after upgrades.

## Legacy SQLite conversion

The shared tables on `architecture-chnages` and `improvements` at `ae282b1` open directly. The older `master` at `53b4d17` used `cluster_registry.table_name` and per-cluster child tables. Startup stops on that format before adding any tables. Convert only an offline, verified SQLite backup in a restricted directory. Keep the original file, its sidecars and a separate recovery copy. Stop writers and disable scheduling first.

```sh
python migrate_legacy.py /private/legacy-copy.db /private/dashboard-new.db
```

The source opens read-only. The destination must be a new path on a filesystem supporting hard links. The converter preserves cluster IDs and timestamps, allocates child IDs, restricts workload data to the displayed fields, checks foreign keys and database integrity, and only then publishes the file. It rejects missing legacy tables and populated mixed schemas. Investigate those cases separately and retain both sets of records.

Compare cluster identities, timestamps, node groups, add-ons, Fargate profiles and access records with the backup. Test the new file using a separate non-demo instance with both collection and upgrades disabled. Set `DATABASE_URL` to that file only after verification. For rollback, use a separate restored copy in the original format.

## Deployment, backup and rollback

1. Test a copy of the cache privately. With the application stopped, preserve a verified backup in restricted storage, including any SQLite journal or WAL sidecars. For an online backup use SQLite's backup API. Test recovery into a separate path.
2. Start with collection disabled, upgrades disabled and real credentials supplied by the deployment environment. For a container build use `docker build -t eks-dashboard:local .`. Mount persistent writable storage at `/data` for UID and GID 10001. Leave the example database override commented out to use the image default. Supply AWS credentials through the runtime identity. The Compose example is demo-only.
3. Run **one worker and one replica**. Monitor probes, refresh state, last snapshot times and application logs. Check account access, partial results and stream behavior in staging. Confirm TLS, identity and authorization before allowing network users. Enable scheduling only when these checks pass.
4. To roll back, stop the new service and preserve its DB. Run the previous release with its own dependency set against a separate restored copy. The previous app starts collection automatically and can remove records after discovery failure. Keep it isolated from live accounts and public traffic until that behavior is addressed. Reverting dashboard code does not reverse AWS updates.

## Troubleshooting

| Symptom | Check |
|---|---|
| 503 or login loop | Confirm mode, password settings and browser credential cache. Check database directory permissions and schema. |
| Empty inventory | Verify account role ARNs and regions, then run a manual refresh as admin. No roles means cache-only. |
| Partial inventory | Check role trust, regional permissions, Kubernetes RBAC, VPC routing, DNS and certificate data. Inspect unavailable sections. |
| 403 on POST | Check role, proxy scheme, Host and Origin. Use the intent header for non-browser calls. |
| Empty graphs | Verify metric publication, dimensions, permissions and timestamps. The demo has no live metrics. |
| Repeated 409 | Inspect refresh status. Ensure only one server process is running. |

See the [engineering report](docs/MODERNIZATION_REPORT.md) and [progress checklist](MODERNIZATION_PROGRESS.md) for evidence, limitations and next steps.
