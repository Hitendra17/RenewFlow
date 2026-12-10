# Azure deployment runbook

Phase 8 defines a repeatable Azure Container Apps deployment for the API, Temporal worker, renewal scheduler, and React frontend. The business database is Azure SQL. Temporal history remains in Temporal Cloud (or a separate supported Temporal backend); it is never stored in Azure SQL.

## Resources and security boundaries

`infrastructure/azure/deployment.bicep` provisions an Azure Container Registry, a user-assigned managed identity, Key Vault, Log Analytics workspace, workspace-based Application Insights, a Container Apps environment, Azure SQL server/database, three backend Container Apps, one frontend Container App, and a manual Alembic migration job. `deploy.sh foundation` adds SQL firewall rules for the operator IP and the environment's current outbound IPs.

- Container Apps ingress is HTTPS-only. The API and web app receive platform-managed TLS endpoints.
- The SQL database requires TLS 1.2. Its firewall permits only the Container Apps environment's current outbound IPs and the explicitly supplied operator IP. Azure-wide firewall access is not enabled.
- Containers pull from private ACR using the managed identity with `AcrPull`; the ACR admin account is disabled.
- Runtime secrets are references to Key Vault secrets. The managed identity has `Key Vault Secrets User` access. Do not pass live secrets as plain Bicep parameters or commit them.
- Application Insights receives traces through the Azure Monitor OpenTelemetry distro. Container Apps stdout/stderr logs go to the Log Analytics workspace.
- Temporal Cloud connection uses an API key with TLS. The namespace setting should use Temporal's Cloud namespace/account format, such as `namespace-id.account-id`.
- Azure SQL is public-network reachable only through its firewall rules in this baseline. Azure Container Apps outbound IPs can change when the environment is changed; update the SQL firewall rules after such changes. For stricter private-only networking, add VNet integration and private endpoints before a regulated production rollout.

## Prerequisites

Install a current Azure CLI with the Container Apps extension and Bicep support; Docker is needed only for local image builds (the deployment script uses ACR remote builds). Sign in to the intended subscription and register `Microsoft.App`, `Microsoft.ContainerRegistry`, `Microsoft.Insights`, `Microsoft.KeyVault`, `Microsoft.ManagedIdentity`, `Microsoft.OperationalInsights`, and `Microsoft.Sql` resource providers. The deploying identity needs resource-group deployment rights, role-assignment write access, and Key Vault secret write access.

For GitHub Actions, configure a federated credential for the repository's `production` environment and add the values listed in [deploy-azure.yml](../.github/workflows/deploy-azure.yml) as GitHub environment secrets/variables. The workflow uses OIDC; it does not store an Azure client secret.

## Stage 1: create Azure foundation

Choose a resource group, a supported Azure region, a 3–12 character lowercase resource prefix, an SQL administrator login/password, and your current public IPv4 address. The SQL administrator is for provisioning only; do not use it in application connection strings.

```sh
export AZURE_RESOURCE_GROUP=rg-renewflow-prod
export AZURE_LOCATION=eastus2
export RENEWFLOW_PREFIX=renewflow
export AZURE_OPERATOR_IP=203.0.113.10
export SQL_ADMIN_LOGIN=renewflow_sql_admin
read -rs SQL_ADMIN_PASSWORD
export SQL_ADMIN_PASSWORD
bash infrastructure/azure/deploy.sh foundation
```

The Bicep deployment outputs the SQL server name, ACR, Key Vault, Container Apps environment, and runtime identity names. Use the SQL server name from the deployment output. Replace the sample address above with your real public IP.

## Stage 2: create least-privilege database users

Connect to the new `renewflow` database as the SQL administrator over TLS. Generate distinct random hexadecimal passwords for `renewflow_app` and `renewflow_migrator`, then run `infrastructure/azure/create_app_users.sql` with SQLCMD variables. The runtime principal gets database reader/writer roles. The migration principal additionally gets `db_ddladmin` so Alembic can apply schema changes. Keep the administrator credentials out of the application configuration.

Create two SQLAlchemy connection URLs, percent-encoding password characters:

```text
mssql+aioodbc://renewflow_app:ENCODED_RUNTIME_PASSWORD@SERVER.database.windows.net:1433/renewflow?driver=ODBC+Driver+18+for+SQL+Server&Encrypt=yes&TrustServerCertificate=no
mssql+aioodbc://renewflow_migrator:ENCODED_MIGRATION_PASSWORD@SERVER.database.windows.net:1433/renewflow?driver=ODBC+Driver+18+for+SQL+Server&Encrypt=yes&TrustServerCertificate=no
```

The backend image installs Microsoft ODBC Driver 18 when `INSTALL_ODBC_DRIVER=true`. Driver 18 supports Debian Linux and ARM64 on supported releases; the image here targets Debian 12. See [Microsoft's ODBC Driver 18 Linux installation guide](https://learn.microsoft.com/en-us/sql/connect/odbc/linux/installing-the-microsoft-odbc-driver-for-sql-server-on-linux).

## Stage 3: store secrets, build, migrate, and publish

Set the following environment variables in a protected shell or GitHub production environment:

- `DATABASE_URL`: runtime connection URL for `renewflow_app`.
- `MIGRATION_DATABASE_URL`: migration connection URL for `renewflow_migrator`.
- `AUTH_TOKEN_SECRET`: unique random value with at least 32 characters.
- `TEMPORAL_ADDRESS`, `TEMPORAL_NAMESPACE`, `TEMPORAL_API_KEY`: Temporal Cloud endpoint, namespace/account ID, and API key.
- `SQL_ADMIN_LOGIN`, `SQL_ADMIN_PASSWORD`: retained for repeatable Azure SQL resource deployments; the password is a secure Bicep parameter and is not supplied to app containers.

Then run:

```sh
bash infrastructure/azure/deploy.sh apps
```

The script writes app secrets to Key Vault, builds the API image with ODBC Driver 18 and the frontend image with the generated API URL, deploys the apps, starts the Alembic Container Apps job, waits for the migration execution to succeed, then checks API liveness, SQL readiness, Temporal connectivity, and frontend availability. If a health check times out, inspect the Container Apps logs and endpoint responses before opening traffic.

Create the first administrator from the API container using an interactive console so the password is not in shell history or a process argument:

```sh
az containerapp exec --resource-group "$AZURE_RESOURCE_GROUP" --name "${RENEWFLOW_PREFIX}-api" --command sh
read -r AUTH_BOOTSTRAP_EMAIL
read -rs AUTH_BOOTSTRAP_PASSWORD
export AUTH_BOOTSTRAP_EMAIL AUTH_BOOTSTRAP_PASSWORD
python -m app.infrastructure.auth_bootstrap
unset AUTH_BOOTSTRAP_EMAIL AUTH_BOOTSTRAP_PASSWORD
```

The API requires bearer authentication in production. Sign in through `POST /api/v1/auth/login` to obtain an access token. The Phase 6 web login remains a demo selector, so use the API directly until the frontend is connected to the authentication endpoints; do not route customer traffic to the web portal yet.

## GitHub deployment automation

After the foundation and least-privilege SQL users exist, configure the repository's GitHub `production` environment and run **Deploy RenewFlow to Azure** from Actions. The workflow builds/pushes both images in ACR, deploys the app template, and runs/validates the migration job. Required secrets and variables are declared in the workflow. Its Azure federated credential must be scoped to the repository and `production` environment.

For changes to Bicep, first validate the template and use a what-if deployment in the target subscription. Review SQL SKU, region availability, firewall IPs, secret names, and image tags before applying.

## Monitoring and operations

- Container App ingress uses HTTPS; SQL uses `Encrypt=yes` and `TrustServerCertificate=no`; Temporal Cloud uses TLS and an API key.
- Review API, worker, scheduler and migration job logs in the Container Apps environment's Log Analytics workspace.
- Use Application Insights to inspect request traces, failed requests and SQL dependency timing. The API also retains correlation IDs in structured stdout logs.
- Check `/health/live`, `/health/ready`, and `/health/temporal` after release. API readiness requires Azure SQL; Temporal readiness requires the configured Temporal endpoint.
- Keep API and migration SQL users separate. Rotate the Key Vault connection URL and token secrets when credentials change. Key Vault references use the latest secret version and Container Apps refreshes an unversioned reference periodically.
- Configure budget alerts before deploying. Limit log volume and retention; Azure Monitor charges are driven by ingested/retained data.

## Estimated monthly cost

Planning estimate in USD for one US region, one small SQL database, four minimum Consumption-plan replicas, low application traffic, and under 5 GB/month of Analytics logs. It excludes Temporal Cloud, high availability, outbound data transfer, Azure Communication Services, support, tax, and reserved-capacity discounts.

| Resource | Planning estimate |
| --- | ---: |
| Azure SQL Standard S0 | About $15/month at Microsoft's published US list price |
| Azure Container Apps | Roughly $5–$50/month at this small always-warm footprint; Consumption usage has subscription-level free grants and lower idle rates |
| Azure Container Registry Basic | Roughly $5–$10/month, depending on region and included image storage |
| Log Analytics / Application Insights | $0 at very low volume within the applicable free allowance; budget $0–$25/month as telemetry grows |
| Key Vault and remaining platform resources | Usually a few dollars/month at low request volume |
| **Indicative total** | **About $25–$100/month, before Temporal Cloud and variable traffic/monitoring** |

The SQL list price and Container Apps' free grants/consumption billing are documented on Microsoft's [Azure SQL pricing](https://azure.microsoft.com/en-us/pricing/details/azure-sql-database/single/), [Container Apps pricing](https://azure.microsoft.com/en-us/pricing/details/container-apps/), [Container Registry pricing](https://azure.microsoft.com/en-us/pricing/details/container-registry/), and [Azure Monitor pricing](https://azure.microsoft.com/en-us/pricing/details/monitor/) pages. Actual cost depends on subscription offer, region, SQL utilization, number of active replicas, and log volume; use the Azure Pricing Calculator and budget alerts before provisioning.

