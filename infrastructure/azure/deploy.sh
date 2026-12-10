#!/usr/bin/env bash
set -euo pipefail

mode="${1:-}"
: "${AZURE_RESOURCE_GROUP:?Set AZURE_RESOURCE_GROUP}"
: "${AZURE_LOCATION:?Set AZURE_LOCATION (for example eastus2)}"
: "${RENEWFLOW_PREFIX:?Set RENEWFLOW_PREFIX (3-12 lowercase letters/numbers)}"
: "${SQL_ADMIN_LOGIN:?Set SQL_ADMIN_LOGIN}"
: "${SQL_ADMIN_PASSWORD:?Set SQL_ADMIN_PASSWORD}"

template="infrastructure/azure/deployment.bicep"
az account show --only-show-errors >/dev/null

if [[ "$mode" == "foundation" ]]; then
  az group create --name "$AZURE_RESOURCE_GROUP" --location "$AZURE_LOCATION" --only-show-errors >/dev/null
  : "${AZURE_OPERATOR_IP:?Set AZURE_OPERATOR_IP to the public IPv4 address that will create SQL users}"
  az deployment group create \
    --resource-group "$AZURE_RESOURCE_GROUP" \
    --name renewflow-foundation \
    --template-file "$template" \
    --parameters \
      namePrefix="$RENEWFLOW_PREFIX" \
      location="$AZURE_LOCATION" \
      sqlAdminLogin="$SQL_ADMIN_LOGIN" \
      sqlAdminPassword="$SQL_ADMIN_PASSWORD" \
      allowedSqlClientIps="[\"$AZURE_OPERATOR_IP\"]" \
      deployApps=false \
    --only-show-errors
  environment="${RENEWFLOW_PREFIX}-aca-env"
  egress_ips="$(az containerapp env show --resource-group "$AZURE_RESOURCE_GROUP" --name "$environment" --query properties.outboundIpAddresses -o json)"
  sql_server="$(az deployment group show --resource-group "$AZURE_RESOURCE_GROUP" --name renewflow-foundation --query properties.outputs.sqlServerName.value -o tsv)"
  while IFS= read -r ip; do
    [[ -n "$ip" && "$ip" != "null" ]] || continue
    rule_name="aca-$(tr '.' '-' <<<"$ip" | tr -d '\n')"
    az sql server firewall-rule create \
      --resource-group "$AZURE_RESOURCE_GROUP" \
      --server "$sql_server" \
      --name "$rule_name" \
      --start-ip-address "$ip" \
      --end-ip-address "$ip" \
      --only-show-errors >/dev/null
  done < <(python3 -c 'import json,sys; print("\n".join(json.load(sys.stdin) or []))' <<<"$egress_ips")
  exit 0
fi

if [[ "$mode" != "apps" ]]; then
  echo "Usage: infrastructure/azure/deploy.sh foundation|apps" >&2
  exit 2
fi

: "${DATABASE_URL:?Set DATABASE_URL for the least-privilege runtime SQL user}"
: "${MIGRATION_DATABASE_URL:?Set MIGRATION_DATABASE_URL for the migration SQL user}"
: "${AUTH_TOKEN_SECRET:?Set AUTH_TOKEN_SECRET to a random value of at least 32 characters}"
: "${TEMPORAL_ADDRESS:?Set TEMPORAL_ADDRESS for Temporal Cloud}"
: "${TEMPORAL_NAMESPACE:?Set TEMPORAL_NAMESPACE for Temporal Cloud}"
: "${TEMPORAL_API_KEY:?Set TEMPORAL_API_KEY for Temporal Cloud}"
: "${IMAGE_TAG:=$(git rev-parse --short HEAD 2>/dev/null || date +%Y%m%d%H%M%S)}"

foundation="$(az deployment group show --resource-group "$AZURE_RESOURCE_GROUP" --name renewflow-foundation --query properties.outputs -o json)"
registry="$(python3 -c 'import json,sys; print(json.load(sys.stdin)["registryName"]["value"])' <<<"$foundation")"
vault="$(python3 -c 'import json,sys; print(json.load(sys.stdin)["keyVaultName"]["value"])' <<<"$foundation")"
environment="$(python3 -c 'import json,sys; print(json.load(sys.stdin)["containerAppsEnvironmentName"]["value"])' <<<"$foundation")"
api_name="$(python3 -c 'import json,sys; print(json.load(sys.stdin)["apiContainerAppName"]["value"])' <<<"$foundation")"
frontend_name="$(python3 -c 'import json,sys; print(json.load(sys.stdin)["frontendContainerAppName"]["value"])' <<<"$foundation")"
job_name="$(python3 -c 'import json,sys; print(json.load(sys.stdin)["migrationJobName"]["value"])' <<<"$foundation")"
insights="$(python3 -c 'import json,sys; print(json.load(sys.stdin)["applicationInsightsName"]["value"])' <<<"$foundation")"

set_secret() {
  local secret_name="$1"
  local secret_value="$2"
  az keyvault secret set --vault-name "$vault" --name "$secret_name" --value "$secret_value" --query id -o tsv --only-show-errors >/dev/null
}

set_secret database-url "$DATABASE_URL"
set_secret migration-database-url "$MIGRATION_DATABASE_URL"
set_secret auth-token-secret "$AUTH_TOKEN_SECRET"
set_secret temporal-api-key "$TEMPORAL_API_KEY"

az acr build \
  --registry "$registry" \
  --image "renewflow/backend:$IMAGE_TAG" \
  --file Dockerfile.backend \
  --build-arg INSTALL_ODBC_DRIVER=true \
  .

domain="$(az containerapp env show --resource-group "$AZURE_RESOURCE_GROUP" --name "$environment" --query properties.defaultDomain -o tsv)"
api_url="https://${api_name}.${domain}/api/v1"
az acr build \
  --registry "$registry" \
  --image "renewflow/frontend:$IMAGE_TAG" \
  --file Dockerfile.frontend \
  --build-arg "VITE_API_BASE_URL=$api_url" \
  .

insights_connection="$(az monitor app-insights component show --resource-group "$AZURE_RESOURCE_GROUP" --app "$insights" --query connectionString -o tsv)"
web_url="https://${frontend_name}.${domain}"
az deployment group create \
  --resource-group "$AZURE_RESOURCE_GROUP" \
  --name renewflow-apps \
  --template-file "$template" \
  --parameters \
    namePrefix="$RENEWFLOW_PREFIX" \
    location="$AZURE_LOCATION" \
    sqlAdminLogin="$SQL_ADMIN_LOGIN" \
    sqlAdminPassword="$SQL_ADMIN_PASSWORD" \
    deployApps=true \
    backendImage="${registry}.azurecr.io/renewflow/backend:$IMAGE_TAG" \
    frontendImage="${registry}.azurecr.io/renewflow/frontend:$IMAGE_TAG" \
    temporalAddress="$TEMPORAL_ADDRESS" \
    temporalNamespace="$TEMPORAL_NAMESPACE" \
    applicationInsightsConnectionString="$insights_connection" \
    renewalPortalUrl="$web_url/renewal" \
  --only-show-errors

execution="$(az containerapp job start --resource-group "$AZURE_RESOURCE_GROUP" --name "$job_name" --only-show-errors -o json)"
execution_name="$(python3 -c 'import json,sys; print(json.load(sys.stdin)["name"])' <<<"$execution")"
if [[ -z "$execution_name" || "$execution_name" == "None" ]]; then
  echo "Could not find the migration job execution." >&2
  exit 1
fi

for attempt in $(seq 1 60); do
  state="$(az containerapp job execution show --resource-group "$AZURE_RESOURCE_GROUP" --name "$job_name" --job-execution-name "$execution_name" --query properties.status -o tsv)"
  case "$state" in
    Succeeded) echo "Database migration completed successfully."; break ;;
    Failed|Stopped|Degraded) echo "Database migration ended with status $state." >&2; exit 1 ;;
  esac
  sleep 5
done
if [[ "${state:-}" != "Succeeded" ]]; then
  echo "Database migration did not finish within five minutes. Check the Container Apps job logs." >&2
  exit 1
fi

api_root="${api_url%/api/v1}"
echo "Waiting for API database and Temporal health checks..."
for attempt in $(seq 1 60); do
  if curl --silent --fail "$api_root/health/live" >/dev/null \
    && curl --silent --fail "$api_root/health/ready" >/dev/null \
    && curl --silent --fail "$api_root/health/temporal" >/dev/null \
    && curl --silent --fail --head "$web_url/" >/dev/null; then
    echo "API, Azure SQL, Temporal, and frontend health checks passed."
    exit 0
  fi
  sleep 5
done
echo "Deployment health checks did not pass within five minutes. Check Container Apps logs and health endpoints." >&2
exit 1
