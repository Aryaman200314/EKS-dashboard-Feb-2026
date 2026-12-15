# Development PostgreSQL on AWS

The application will initially run on a laptop. `rds-dev.yaml` prepares a
private, single-AZ RDS PostgreSQL instance in an existing AWS network.
Nothing in this directory deploys automatically, and the application still
uses its existing database configuration.

## Proposed configuration

| Setting | Value |
| --- | --- |
| Engine | PostgreSQL; exact supported version selected in the target Region |
| Instance | `db.t4g.micro` initially; `db.t4g.small` is an allowed alternative |
| Availability | Single-AZ development instance |
| Storage | 20 GiB gp3, with autoscaling up to 50 GiB |
| Network | Private endpoint, inbound port 5432 from one approved security group |
| Encryption | Encrypted storage and required TLS connections |
| Admin credentials | Generated and managed by RDS in Secrets Manager |
| Backups | Three-day automated backup retention |
| Deletion | Protected by default; snapshots retained on deletion/replacement |
| Application database | `eksdashboard` |

The template creates a DB subnet group, a database security group, a parameter
group, and the database. It does not create a VPC, subnets, EC2 instances,
VPNs, NAT gateways, or VPC endpoints. The PostgreSQL parameter-group family is
derived from the supplied engine version; verify that family before deployment.

## Inputs still needed

1. Target AWS account, Region, and authenticated CLI profile.
2. An existing VPC and at least two private subnets in different Availability
   Zones. A single-AZ RDS instance still needs a suitable DB subnet group.
3. An approved client security group in that VPC, attached to a host that can
   reach the database. For laptop access, an existing SSM-managed EC2 instance
   is the intended tunnel host.
4. A supported PostgreSQL minor version and an instance class available together
   in that Region.

Authenticate through the organization's approved AWS sign-in method. Do not
put AWS keys, database passwords, or secret values in this repository or chat.
After authentication, identify the account with `aws sts get-caller-identity`
using the selected profile. Verify engine availability with
`aws rds describe-db-engine-versions` and engine/class compatibility with
`aws rds describe-orderable-db-instance-options`.

Before provisioning, inventory existing networking and SSM hosts, calculate
the regional cost, and validate the template with AWS CloudFormation. Prepare
a change set with the actual parameter values and inspect it before execution.
An account and Region have not yet been selected, so no deployment command with
real targets is provided here.

## Laptop connection

The intended connection is:

```text
Laptop -> Systems Manager tunnel -> existing managed EC2 host -> private RDS
```

The tunnel host needs routing and outbound access to RDS on port 5432, an online
SSM Agent, and connectivity to Systems Manager. The laptop needs authenticated
AWS CLI access and the Session Manager plugin. The developer's IAM permissions
must allow the chosen session target and port-forwarding document. Do not add
public inbound SSH or database rules for this path.

Once real targets are known, use the SSM document
`AWS-StartPortForwardingSessionToRemoteHost` with these parameters:

```json
{
  "host": ["REPLACE_WITH_RDS_ENDPOINT"],
  "portNumber": ["5432"],
  "localPortNumber": ["15432"]
}
```

Start the session against the approved managed instance using the selected
profile and Region, and keep it open while using the database. The target is
the managed EC2 instance, not the RDS identifier. If there is no suitable host,
choose a connection approach and include its additional cost before deployment.
An existing VPN connection can also provide private access, but its database
security-group rules must match that network design.

Use certificate-verified TLS for PostgreSQL. With a libpq-based client, specify
the real RDS endpoint as `host`, `127.0.0.1` as `hostaddr`, local port `15432`,
`sslmode=verify-full`, and the downloaded AWS RDS CA bundle as `sslrootcert`.
This allows hostname verification against the RDS endpoint while traffic uses
the local tunnel. Verifying a certificate against `localhost` would fail.

## Application integration after provisioning

1. Verify the tunnel and a TLS-authenticated database connection.
2. Use the admin identity for setup and create a separate application user with
   only the required database privileges. Keep migration privileges separate.
3. Add a compatible PostgreSQL driver to the application dependencies.
4. Remove the unconditional SQLite-only `check_same_thread` connection argument
   in `database.py`; changing `DATABASE_URL` alone is insufficient.
5. Introduce and apply schema migrations, then decide whether to import existing
   SQLite records or populate the new database through a controlled collection.
6. Configure application credentials outside source control and verify basic
   reads/writes before enabling background collection.

## Cost and cleanup

Cost includes the RDS instance, storage, the managed secret, applicable backups,
and any additional tunnel-host/network resources. Storage autoscaling can
increase the allocated storage; it does not automatically shrink it. No Free
Tier eligibility or monthly price is assumed.

Deletion protection must be disabled through a deliberate stack update before
removing the database. Retained snapshots can continue to incur storage charges.
A snapshot on replacement preserves the old data for recovery; CloudFormation
does not automatically copy that data into a replacement instance. Treat an
engine-major-version or other replacement change as a separate migration.

## References

- [RDS CloudFormation resource](https://docs.aws.amazon.com/AWSCloudFormation/latest/TemplateReference/aws-resource-rds-dbinstance.html)
- [SSM port forwarding to a remote host](https://docs.aws.amazon.com/systems-manager/latest/userguide/session-manager-working-with-sessions-start.html#sessions-remote-port-forwarding)
- [PostgreSQL TLS on RDS](https://docs.aws.amazon.com/AmazonRDS/latest/UserGuide/PostgreSQL.Concepts.General.SSL.html)
