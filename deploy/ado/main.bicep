// deploy/ado/main.bicep — AEP parallel "-ado" stack on Azure Container Apps.
//
// Fully managed, no VM. Provisions an isolated environment that runs ALONGSIDE
// the existing production stack and never references its resources:
//   • Log Analytics workspace + Container Apps Environment (managed-env-aep-ado)
//   • 6 Container Apps: economics/action-item-engine/control-plane/compressor
//     (internal ingress) + gateway/dashboard (external ingress), all "-ado"
//   • Points at the EXISTING Postgres server but a NEW database litellm_aep_ado
//     (passed in via databaseUrl / migrationDatabaseUrl params) so prod data is
//     untouched.
//
// ONE-TIME ADO SETUP (see azure-pipelines.yml):
//   1. Create ADO project + push repo to Azure Repos.
//   2. Service connections: ARM (aep-ado-arm), ACR (aep-ado-acr).
//   3. Create the NEW database on the existing server:
//        az postgres flexible-server db create -g agent-economics \
//          -s agent-economics-db -d litellm_aep_ado
//   4. Key Vault-linked variable group `aep-ado-secrets` with:
//        DATABASE_URL_ADO, MIGRATION_DATABASE_URL_ADO (…/litellm_aep_ado),
//        LANGFUSE_*, LITELLM_MASTER_KEY, AEP_API_KEY, AEP_CONTROL_PLANE_KEY,
//        AZURE_API_KEY, AZURE_API_BASE, ACR_PUSH_USER, ACR_PUSH_PASS
//   5. ADO Environment `aep-ado` with an approval gate (Pipelines → Environments).

@description('Azure region.')
param location string = resourceGroup().location

@description('ACR login server, e.g. cneplatformacr.azurecr.io')
param acrLoginServer string

@description('Image tag to deploy (pipeline Build.BuildId).')
param imageTag string

@description('ACR admin username (pull creds for the apps).')
@secure()
param acrUser string
@secure()
param acrPass string

@description('Postgres connection (PgBouncer 6432) for the NEW database litellm_aep_ado.')
@secure()
param databaseUrl string
@description('Direct 5432 connection for the NEW database (Alembic).')
@secure()
param migrationDatabaseUrl string

@secure()
param langfusePublicKey string
@secure()
param langfuseSecretKey string
param langfuseHost string = 'https://us.cloud.langfuse.com'
@secure()
param litellmMasterKey string
@secure()
param aepApiKey string
@secure()
param aepControlPlaneKey string
@secure()
param azureApiKey string
param azureApiBase string = ''

@description('Demo/sandbox project keys excluded from all metrics. "default" is intentionally NOT included — it is the shared bucket for untagged spend and internal system-agent traffic, and must stay visible.')
param excludedProjectKeys string = 'bfs-loan-origination,abi,aep-assistant,support-copilot,Vehicle-diagnostic,vehicle-diagnostics-peragent,deploy-verify,aep-internal,travel-demo'

var prefix = 'aep'
var suffix = 'ado'
var envName = 'managed-env-${prefix}-${suffix}'
var lawName = 'law-${prefix}-${suffix}'

// ─────────────────────────────────────────────────────────────────────────────
// Log Analytics + Container Apps Environment
// ─────────────────────────────────────────────────────────────────────────────
resource law 'Microsoft.OperationalInsights/workspaces@2023-09-01' = {
  name: lawName
  location: location
  properties: {
    sku: { name: 'PerGB2018' }
    retentionInDays: 30
  }
}

resource containerEnv 'Microsoft.App/managedEnvironments@2024-03-01' = {
  name: envName
  location: location
  properties: {
    appLogsConfiguration: {
      destination: 'log-analytics'
      logAnalyticsConfiguration: {
        customerId: law.properties.customerId
        sharedKey: law.listKeys().primarySharedKey
      }
    }
  }
}

// Internal apps are addressed at <name>.internal.<defaultDomain> over https.
var domain = containerEnv.properties.defaultDomain
var economicsUrl = 'https://aep-economics-${suffix}.internal.${domain}'
var controlPlaneUrl = 'https://aep-control-plane-${suffix}.internal.${domain}'
var compressorUrl = 'https://aep-compressor-${suffix}.internal.${domain}'

var registries = [
  {
    server: acrLoginServer
    username: acrUser
    passwordSecretRef: 'acr-pass'
  }
]
var baseSecrets = [
  { name: 'acr-pass', value: acrPass }
  { name: 'database-url', value: databaseUrl }
  { name: 'langfuse-public-key', value: langfusePublicKey }
  { name: 'langfuse-secret-key', value: langfuseSecretKey }
  { name: 'litellm-master-key', value: litellmMasterKey }
  { name: 'aep-api-key', value: aepApiKey }
  { name: 'aep-control-plane-key', value: aepControlPlaneKey }
  { name: 'azure-api-key', value: azureApiKey }
  { name: 'migration-database-url', value: migrationDatabaseUrl }
]

// Shared env vars every backend gets.
var commonEnv = [
  { name: 'DATABASE_URL', secretRef: 'database-url' }
  { name: 'LANGFUSE_PUBLIC_KEY', secretRef: 'langfuse-public-key' }
  { name: 'LANGFUSE_SECRET_KEY', secretRef: 'langfuse-secret-key' }
  { name: 'LANGFUSE_HOST', value: langfuseHost }
  { name: 'AEP_EXCLUDED_PROJECT_KEYS', value: excludedProjectKeys }
]

// ─────────────────────────────────────────────────────────────────────────────
// economics :8001 (internal)
// ─────────────────────────────────────────────────────────────────────────────
resource economics 'Microsoft.App/containerApps@2024-03-01' = {
  name: 'aep-economics-${suffix}'
  location: location
  properties: {
    managedEnvironmentId: containerEnv.id
    configuration: {
      activeRevisionsMode: 'Single'
      ingress: { external: false, targetPort: 8001, transport: 'auto' }
      registries: registries
      secrets: baseSecrets
    }
    template: {
      containers: [
        {
          name: 'economics'
          image: '${acrLoginServer}/aep/economics-${suffix}:${imageTag}'
          resources: { cpu: json('0.5'), memory: '1Gi' }
          env: commonEnv
        }
      ]
      scale: { minReplicas: 1, maxReplicas: 2 }
    }
  }
}

// ─────────────────────────────────────────────────────────────────────────────
// control-plane :8003 (internal) — runs Alembic-owned schema; migrations run in
// the pipeline Migrate stage, not here.
// ─────────────────────────────────────────────────────────────────────────────
resource controlPlane 'Microsoft.App/containerApps@2024-03-01' = {
  name: 'aep-control-plane-${suffix}'
  location: location
  properties: {
    managedEnvironmentId: containerEnv.id
    configuration: {
      activeRevisionsMode: 'Single'
      ingress: { external: false, targetPort: 8003, transport: 'auto' }
      registries: registries
      secrets: baseSecrets
    }
    template: {
      containers: [
        {
          name: 'control-plane'
          image: '${acrLoginServer}/aep/control-plane-${suffix}:${imageTag}'
          resources: { cpu: json('0.5'), memory: '1Gi' }
          env: concat(commonEnv, [
            { name: 'MIGRATION_DATABASE_URL', secretRef: 'migration-database-url' }
            { name: 'LITELLM_MASTER_KEY', secretRef: 'litellm-master-key' }
            { name: 'AEP_API_KEY', secretRef: 'aep-api-key' }
          ])
        }
      ]
      scale: { minReplicas: 1, maxReplicas: 1 }
    }
  }
}

// ─────────────────────────────────────────────────────────────────────────────
// compressor :8004 (internal)
// ─────────────────────────────────────────────────────────────────────────────
resource compressor 'Microsoft.App/containerApps@2024-03-01' = {
  name: 'aep-compressor-${suffix}'
  location: location
  properties: {
    managedEnvironmentId: containerEnv.id
    configuration: {
      activeRevisionsMode: 'Single'
      ingress: { external: false, targetPort: 8004, transport: 'auto' }
      registries: registries
      secrets: baseSecrets
    }
    template: {
      containers: [
        {
          name: 'compressor'
          image: '${acrLoginServer}/aep/compressor-${suffix}:${imageTag}'
          resources: { cpu: json('1.0'), memory: '2Gi' }
          env: commonEnv
        }
      ]
      scale: { minReplicas: 1, maxReplicas: 1 }
    }
  }
}

// ─────────────────────────────────────────────────────────────────────────────
// action-item-engine :8002 (internal) — needs economics/control-plane/compressor URLs
// ─────────────────────────────────────────────────────────────────────────────
resource aie 'Microsoft.App/containerApps@2024-03-01' = {
  name: 'aep-action-item-engine-${suffix}'
  location: location
  properties: {
    managedEnvironmentId: containerEnv.id
    configuration: {
      activeRevisionsMode: 'Single'
      ingress: { external: false, targetPort: 8002, transport: 'auto' }
      registries: registries
      secrets: baseSecrets
    }
    template: {
      containers: [
        {
          name: 'action-item-engine'
          image: '${acrLoginServer}/aep/action-item-engine-${suffix}:${imageTag}'
          resources: { cpu: json('0.5'), memory: '1Gi' }
          env: concat(commonEnv, [
            { name: 'AEP_CONTROL_PLANE_KEY', secretRef: 'aep-control-plane-key' }
            { name: 'AEP_API_KEY', secretRef: 'aep-api-key' }
            { name: 'LITELLM_MASTER_KEY', secretRef: 'litellm-master-key' }
            { name: 'ECONOMICS_SERVICE_URL', value: economicsUrl }
            { name: 'CONTROL_PLANE_URL', value: controlPlaneUrl }
            { name: 'COMPRESSOR_URL', value: compressorUrl }
            { name: 'RULE_EVAL_INTERVAL_SECONDS', value: '3600' }
            { name: 'RULE_EVAL_TIMEOUT_SECONDS', value: '600' }
          ])
        }
      ]
      scale: { minReplicas: 1, maxReplicas: 1 }
    }
  }
  dependsOn: [ economics, controlPlane, compressor ]
}

// ─────────────────────────────────────────────────────────────────────────────
// gateway :4000 (EXTERNAL) — LiteLLM proxy
// ─────────────────────────────────────────────────────────────────────────────
resource gateway 'Microsoft.App/containerApps@2024-03-01' = {
  name: 'aep-gateway-${suffix}'
  location: location
  properties: {
    managedEnvironmentId: containerEnv.id
    configuration: {
      activeRevisionsMode: 'Single'
      ingress: { external: true, targetPort: 4000, transport: 'auto' }
      registries: registries
      secrets: concat(baseSecrets, [ { name: 'azure-api-base', value: azureApiBase } ])
    }
    template: {
      containers: [
        {
          name: 'gateway'
          image: '${acrLoginServer}/aep/gateway-${suffix}:${imageTag}'
          resources: { cpu: json('1.0'), memory: '2Gi' }
          env: concat(commonEnv, [
            { name: 'LITELLM_MASTER_KEY', secretRef: 'litellm-master-key' }
            { name: 'DATABASE_URL', secretRef: 'database-url' }
            { name: 'AZURE_API_KEY', secretRef: 'azure-api-key' }
            { name: 'AZURE_API_BASE', value: azureApiBase }
            { name: 'CONTROL_PLANE_URL', value: controlPlaneUrl }
            { name: 'COMPRESSOR_URL', value: compressorUrl }
          ])
        }
      ]
      scale: { minReplicas: 1, maxReplicas: 2 }
    }
  }
  dependsOn: [ controlPlane, compressor ]
}

// ─────────────────────────────────────────────────────────────────────────────
// dashboard :3000 (EXTERNAL) — Next.js
// ─────────────────────────────────────────────────────────────────────────────
resource dashboard 'Microsoft.App/containerApps@2024-03-01' = {
  name: 'aep-dashboard-${suffix}'
  location: location
  properties: {
    managedEnvironmentId: containerEnv.id
    configuration: {
      activeRevisionsMode: 'Single'
      ingress: { external: true, targetPort: 3000, transport: 'auto' }
      registries: registries
      secrets: baseSecrets
    }
    template: {
      containers: [
        {
          name: 'dashboard'
          image: '${acrLoginServer}/aep/dashboard-${suffix}:${imageTag}'
          resources: { cpu: json('0.5'), memory: '1Gi' }
          env: [
            { name: 'ECONOMICS_SERVICE_URL', value: economicsUrl }
            { name: 'AIE_SERVICE_URL', value: 'https://aep-action-item-engine-${suffix}.internal.${domain}' }
            { name: 'ACTION_ITEM_ENGINE_URL', value: 'https://aep-action-item-engine-${suffix}.internal.${domain}' }
            { name: 'CONTROL_PLANE_URL', value: controlPlaneUrl }
            { name: 'COMPRESSOR_URL', value: compressorUrl }
            { name: 'LITELLM_URL', value: 'https://${gateway.properties.configuration.ingress.fqdn}' }
            { name: 'AEP_API_KEY', secretRef: 'aep-api-key' }
            { name: 'AEP_MASTER_KEY', secretRef: 'litellm-master-key' }
          ]
        }
      ]
      scale: { minReplicas: 1, maxReplicas: 2 }
    }
  }
  dependsOn: [ economics, aie, controlPlane, compressor, gateway ]
}

// ─────────────────────────────────────────────────────────────────────────────
output dashboardUrl string = 'https://${dashboard.properties.configuration.ingress.fqdn}'
output gatewayUrl string = 'https://${gateway.properties.configuration.ingress.fqdn}'
output environment string = containerEnv.name
