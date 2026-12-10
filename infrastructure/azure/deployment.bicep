targetScope = 'resourceGroup'

@description('Short lowercase prefix used for Azure resource names.')
@minLength(3)
@maxLength(12)
param namePrefix string

param location string = resourceGroup().location
param deployApps bool = false
param backendImage string = ''
param frontendImage string = ''
param sqlAdminLogin string
@secure()
param sqlAdminPassword string
param sqlSkuName string = 'S0'
param sqlSkuTier string = 'Standard'
param sqlSkuCapacity int = 10
@description('Trusted operator IPv4 addresses in CIDR-free form. Container Apps egress addresses are added by deploy.sh after environment creation.')
param allowedSqlClientIps array = []
param apiMinReplicas int = 1
param apiMaxReplicas int = 3
param workerReplicas int = 1
param temporalAddress string = ''
@description('Temporal Cloud namespace, usually namespace-id.account-id. Required for deployApps=true.')
param temporalNamespace string = ''
param applicationInsightsConnectionString string = ''
param notificationProvider string = 'mock'
param renewalPortalUrl string = ''

var suffix = uniqueString(subscription().id, resourceGroup().id)
var acrName = toLower(replace('${namePrefix}acr${suffix}', '-', ''))
var keyVaultName = toLower(take('${namePrefix}-kv-${suffix}', 24))
var identityName = '${namePrefix}-runtime-id'
var environmentName = '${namePrefix}-aca-env'
var sqlServerName = toLower(take('${namePrefix}-sql-${suffix}', 63))
var databaseName = 'renewflow'
var apiName = '${namePrefix}-api'
var workerName = '${namePrefix}-worker'
var schedulerName = '${namePrefix}-scheduler'
var frontendName = '${namePrefix}-web'
var migrationJobName = '${namePrefix}-migrate'
var apiFqdn = '${apiName}.${acaEnv.properties.defaultDomain}'
var frontendFqdn = '${frontendName}.${acaEnv.properties.defaultDomain}'
var backendImageValue = empty(backendImage) ? 'mcr.microsoft.com/azuredocs/containerapps-helloworld:latest' : backendImage
var frontendImageValue = empty(frontendImage) ? 'mcr.microsoft.com/azuredocs/containerapps-helloworld:latest' : frontendImage
var acrPullRoleId = '7f951dda-4ed3-4680-a7ca-43fe172d538d'
var keyVaultSecretsUserRoleId = '4633458b-17de-408a-b874-0445c86b69e6'

resource registry 'Microsoft.ContainerRegistry/registries@2023-07-01' = {
  name: acrName
  location: location
  sku: { name: 'Basic' }
  properties: {
    adminUserEnabled: false
    publicNetworkAccess: 'Enabled'
  }
}

resource runtimeIdentity 'Microsoft.ManagedIdentity/userAssignedIdentities@2023-01-31' = {
  name: identityName
  location: location
}

resource acrPullAssignment 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(registry.id, runtimeIdentity.id, acrPullRoleId)
  scope: registry
  properties: {
    principalId: runtimeIdentity.properties.principalId
    principalType: 'ServicePrincipal'
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', acrPullRoleId)
  }
}

resource vault 'Microsoft.KeyVault/vaults@2023-07-01' = {
  name: keyVaultName
  location: location
  properties: {
    tenantId: subscription().tenantId
    sku: {
      family: 'A'
      name: 'standard'
    }
    enableRbacAuthorization: true
    enablePurgeProtection: true
    publicNetworkAccess: 'Enabled'
    networkAcls: {
      bypass: 'AzureServices'
      defaultAction: 'Allow'
    }
  }
}

resource vaultSecretsAssignment 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(vault.id, runtimeIdentity.id, keyVaultSecretsUserRoleId)
  scope: vault
  properties: {
    principalId: runtimeIdentity.properties.principalId
    principalType: 'ServicePrincipal'
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', keyVaultSecretsUserRoleId)
  }
}

resource workspace 'Microsoft.OperationalInsights/workspaces@2023-09-01' = {
  name: '${namePrefix}-logs'
  location: location
  properties: {
    retentionInDays: 30
    features: { enableLogAccessUsingOnlyResourcePermissions: true }
    sku: { name: 'PerGB2018' }
  }
}

resource appInsights 'Microsoft.Insights/components@2020-02-02' = {
  name: '${namePrefix}-insights'
  location: location
  kind: 'web'
  properties: {
    Application_Type: 'web'
    WorkspaceResourceId: workspace.id
    IngestionMode: 'LogAnalytics'
    DisableIpMasking: true
  }
}

resource acaEnv 'Microsoft.App/managedEnvironments@2023-05-01' = {
  name: environmentName
  location: location
  properties: {
    appLogsConfiguration: {
      destination: 'log-analytics'
      logAnalyticsConfiguration: {
        customerId: workspace.properties.customerId
        sharedKey: workspace.listKeys().primarySharedKey
      }
    }
  }
}

resource sqlServer 'Microsoft.Sql/servers@2023-08-01-preview' = {
  name: sqlServerName
  location: location
  properties: {
    administratorLogin: sqlAdminLogin
    administratorLoginPassword: sqlAdminPassword
    minimalTlsVersion: '1.2'
    publicNetworkAccess: 'Enabled'
  }
}

resource sqlDatabase 'Microsoft.Sql/servers/databases@2023-08-01-preview' = {
  parent: sqlServer
  name: databaseName
  location: location
  sku: {
    name: sqlSkuName
    tier: sqlSkuTier
    capacity: sqlSkuCapacity
  }
  properties: {
    collation: 'SQL_Latin1_General_CP1_CI_AS'
    maxSizeBytes: 268435456000
    zoneRedundant: false
    readScale: 'Disabled'
    requestedBackupStorageRedundancy: 'Local'
  }
}

resource sqlFirewallRules 'Microsoft.Sql/servers/firewallRules@2023-08-01-preview' = [for ip in allowedSqlClientIps: {
  parent: sqlServer
  name: 'allow-${replace(ip, '.', '-')}'
  properties: {
    startIpAddress: ip
    endIpAddress: ip
  }
}]

resource apiApp 'Microsoft.App/containerApps@2023-05-01' = if (deployApps) {
  name: apiName
  location: location
  identity: {
    type: 'UserAssigned'
    userAssignedIdentities: { '${runtimeIdentity.id}': {} }
  }
  properties: {
    managedEnvironmentId: acaEnv.id
    configuration: {
      activeRevisionsMode: 'Single'
      registries: [{
        server: registry.properties.loginServer
        identity: runtimeIdentity.id
      }]
      secrets: [
        {
          name: 'database-url'
          keyVaultUrl: '${vault.properties.vaultUri}secrets/database-url'
          identity: runtimeIdentity.id
        }
        {
          name: 'auth-token-secret'
          keyVaultUrl: '${vault.properties.vaultUri}secrets/auth-token-secret'
          identity: runtimeIdentity.id
        }
        {
          name: 'temporal-api-key'
          keyVaultUrl: '${vault.properties.vaultUri}secrets/temporal-api-key'
          identity: runtimeIdentity.id
        }
      ]
      ingress: {
        external: true
        targetPort: 8000
        transport: 'auto'
        allowInsecure: false
      }
    }
    template: {
      containers: [{
        name: 'api'
        image: backendImageValue
        command: ['uvicorn']
        args: ['app.main:app', '--host', '0.0.0.0', '--port', '8000']
        resources: {
          cpu: json('0.5')
          memory: '1Gi'
        }
        env: [
          { name: 'APP_ENV', value: 'production' }
          { name: 'AUTH_REQUIRED', value: 'true' }
          { name: 'AUTH_TOKEN_SECRET', secretRef: 'auth-token-secret' }
          { name: 'DATABASE_URL', secretRef: 'database-url' }
          { name: 'TEMPORAL_ADDRESS', value: temporalAddress }
          { name: 'TEMPORAL_NAMESPACE', value: temporalNamespace }
          { name: 'TEMPORAL_API_KEY', secretRef: 'temporal-api-key' }
          { name: 'TEMPORAL_TASK_QUEUE', value: 'renewflow' }
          { name: 'CORS_ORIGINS', value: 'https://${frontendFqdn}' }
          { name: 'APPLICATIONINSIGHTS_CONNECTION_STRING', value: applicationInsightsConnectionString }
        ]
        probes: [{
          type: 'Readiness'
          httpGet: {
            path: '/health/ready'
            port: 8000
            scheme: 'HTTP'
          }
          initialDelaySeconds: 15
          periodSeconds: 10
        }]
      }]
      scale: {
        minReplicas: apiMinReplicas
        maxReplicas: apiMaxReplicas
      }
    }
  }
  dependsOn: [acrPullAssignment, vaultSecretsAssignment, sqlDatabase, sqlFirewallRules]
}

resource workerApp 'Microsoft.App/containerApps@2023-05-01' = if (deployApps) {
  name: workerName
  location: location
  identity: {
    type: 'UserAssigned'
    userAssignedIdentities: { '${runtimeIdentity.id}': {} }
  }
  properties: {
    managedEnvironmentId: acaEnv.id
    configuration: {
      activeRevisionsMode: 'Single'
      registries: [{
        server: registry.properties.loginServer
        identity: runtimeIdentity.id
      }]
      secrets: [
        {
          name: 'database-url'
          keyVaultUrl: '${vault.properties.vaultUri}secrets/database-url'
          identity: runtimeIdentity.id
        }
        {
          name: 'temporal-api-key'
          keyVaultUrl: '${vault.properties.vaultUri}secrets/temporal-api-key'
          identity: runtimeIdentity.id
        }
      ]
    }
    template: {
      containers: [{
        name: 'worker'
        image: backendImageValue
        command: ['python']
        args: ['-m', 'app.temporal.worker']
        resources: {
          cpu: json('1.0')
          memory: '2Gi'
        }
        env: [
          { name: 'APP_ENV', value: 'production' }
          { name: 'DATABASE_URL', secretRef: 'database-url' }
          { name: 'TEMPORAL_ADDRESS', value: temporalAddress }
          { name: 'TEMPORAL_NAMESPACE', value: temporalNamespace }
          { name: 'TEMPORAL_API_KEY', secretRef: 'temporal-api-key' }
          { name: 'TEMPORAL_TASK_QUEUE', value: 'renewflow' }
          { name: 'NOTIFICATION_PROVIDER', value: notificationProvider }
          { name: 'RENEWAL_PORTAL_URL', value: renewalPortalUrl }
          { name: 'APPLICATIONINSIGHTS_CONNECTION_STRING', value: applicationInsightsConnectionString }
        ]
      }]
      scale: {
        minReplicas: workerReplicas
        maxReplicas: workerReplicas
      }
    }
  }
  dependsOn: [acrPullAssignment, vaultSecretsAssignment, sqlDatabase, sqlFirewallRules]
}

resource schedulerApp 'Microsoft.App/containerApps@2023-05-01' = if (deployApps) {
  name: schedulerName
  location: location
  identity: {
    type: 'UserAssigned'
    userAssignedIdentities: { '${runtimeIdentity.id}': {} }
  }
  properties: {
    managedEnvironmentId: acaEnv.id
    configuration: {
      activeRevisionsMode: 'Single'
      registries: [{
        server: registry.properties.loginServer
        identity: runtimeIdentity.id
      }]
      secrets: [
        {
          name: 'database-url'
          keyVaultUrl: '${vault.properties.vaultUri}secrets/database-url'
          identity: runtimeIdentity.id
        }
        {
          name: 'temporal-api-key'
          keyVaultUrl: '${vault.properties.vaultUri}secrets/temporal-api-key'
          identity: runtimeIdentity.id
        }
      ]
    }
    template: {
      containers: [{
        name: 'scheduler'
        image: backendImageValue
        command: ['python']
        args: ['-m', 'app.scheduler']
        resources: {
          cpu: json('0.25')
          memory: '0.5Gi'
        }
        env: [
          { name: 'APP_ENV', value: 'production' }
          { name: 'DATABASE_URL', secretRef: 'database-url' }
          { name: 'TEMPORAL_ADDRESS', value: temporalAddress }
          { name: 'TEMPORAL_NAMESPACE', value: temporalNamespace }
          { name: 'TEMPORAL_API_KEY', secretRef: 'temporal-api-key' }
          { name: 'TEMPORAL_TASK_QUEUE', value: 'renewflow' }
          { name: 'APPLICATIONINSIGHTS_CONNECTION_STRING', value: applicationInsightsConnectionString }
        ]
      }]
      scale: {
        minReplicas: 1
        maxReplicas: 1
      }
    }
  }
  dependsOn: [acrPullAssignment, vaultSecretsAssignment, sqlDatabase, sqlFirewallRules]
}

resource frontendApp 'Microsoft.App/containerApps@2023-05-01' = if (deployApps) {
  name: frontendName
  location: location
  identity: {
    type: 'UserAssigned'
    userAssignedIdentities: { '${runtimeIdentity.id}': {} }
  }
  properties: {
    managedEnvironmentId: acaEnv.id
    configuration: {
      activeRevisionsMode: 'Single'
      registries: [{
        server: registry.properties.loginServer
        identity: runtimeIdentity.id
      }]
      ingress: {
        external: true
        targetPort: 80
        transport: 'auto'
        allowInsecure: false
      }
    }
    template: {
      containers: [{
        name: 'frontend'
        image: frontendImageValue
        resources: {
          cpu: json('0.25')
          memory: '0.5Gi'
        }
      }]
      scale: {
        minReplicas: 1
        maxReplicas: 2
      }
    }
  }
  dependsOn: [acrPullAssignment]
}

resource migrationJob 'Microsoft.App/jobs@2024-03-01' = if (deployApps) {
  name: migrationJobName
  location: location
  identity: {
    type: 'UserAssigned'
    userAssignedIdentities: { '${runtimeIdentity.id}': {} }
  }
  properties: {
    environmentId: acaEnv.id
    configuration: {
      triggerType: 'Manual'
      replicaTimeout: 1800
      replicaRetryLimit: 1
      manualTriggerConfig: {
        parallelism: 1
        replicaCompletionCount: 1
      }
      registries: [{
        server: registry.properties.loginServer
        identity: runtimeIdentity.id
      }]
      secrets: [{
        name: 'migration-database-url'
        keyVaultUrl: '${vault.properties.vaultUri}secrets/migration-database-url'
        identity: runtimeIdentity.id
      }]
    }
    template: {
      containers: [{
        name: 'alembic'
        image: backendImageValue
        command: ['alembic']
        args: ['upgrade', 'head']
        resources: {
          cpu: json('0.5')
          memory: '1Gi'
        }
        env: [
          { name: 'APP_ENV', value: 'production' }
          { name: 'DATABASE_URL', secretRef: 'migration-database-url' }
        ]
      }]
    }
  }
  dependsOn: [acrPullAssignment, vaultSecretsAssignment, sqlDatabase, sqlFirewallRules]
}

output registryName string = registry.name
output registryLoginServer string = registry.properties.loginServer
output keyVaultName string = vault.name
output keyVaultUri string = vault.properties.vaultUri
output sqlServerName string = sqlServer.name
output sqlServerFqdn string = sqlServer.properties.fullyQualifiedDomainName
output sqlDatabaseName string = sqlDatabase.name
output containerAppsEnvironmentName string = acaEnv.name
output runtimeIdentityName string = runtimeIdentity.name
output runtimeIdentityResourceId string = runtimeIdentity.id
output runtimeIdentityClientId string = runtimeIdentity.properties.clientId
output apiContainerAppName string = apiName
output apiUrl string = 'https://${apiFqdn}'
output frontendContainerAppName string = frontendName
output frontendUrl string = 'https://${frontendFqdn}'
output migrationJobName string = migrationJobName
output applicationInsightsName string = appInsights.name
