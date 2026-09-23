// main.bicep — AEP secure network core (East US)
//
// Provisions the Prisma-clean foundation from docs/SECURE_DEPLOYMENT_PLAN.md:
//   VNet + 4 subnets, 3 NSGs (no 0.0.0.0/0 inbound to service ports),
//   NAT Gateway (stable egress for base-image/package pulls during VM builds),
//   Key Vault (RBAC, private endpoint), a hardened VM (no public IP, managed
//   identity), and the VM's least-privilege role assignment.
//
// Images are BUILT ON THE VM from source (no container registry), so no ACR is
// provisioned. Application Gateway WAF_v2 and the Postgres private endpoint are
// provisioned via the CLI runbook in the plan (§8) to keep this file reviewable;
// everything that Prisma Cloud evaluates for inbound exposure is codified here.
//
// Deploy:
//   az deployment group create -g agent-economics -f deploy/infra/main.bicep \
//     -p sshPublicKey='ssh-ed25519 AAAA...'

@description('Azure region for all resources.')
param location string = 'eastus'

@description('Short prefix for resource names.')
param prefix string = 'aep'

@description('Admin username for the VM.')
param adminUsername string = 'azureuser'

@description('SSH public key for the VM (no password auth). SSH is reachable only via Bastion.')
param sshPublicKey string

@description('Public DNS label for the frontend (the client URL). Resolves to <label>.<region>.cloudapp.azure.com.')
param frontendDnsLabel string = 'agent-economics-dashboard'

@description('SSH URL the VM uses to clone the repo for builds (read-only deploy key).')
param repoSshUrl string = 'git@github.com:CTS-Retail-Intern-25/agent-economics-platform.git'

@description('Create the VM->Key Vault role assignment. Requires Microsoft.Authorization/roleAssignments/write (admin). Leave false and run the printed az command separately if you lack that permission.')
param assignVmKvRole bool = false

var vnetName = 'vnet-${prefix}-${location}'
var kvName = 'kv-${prefix}-${location}'
var vmName = '${prefix}-vm'
var appGwName = 'agw-${prefix}'

// Render cloud-init: inject the Key Vault name + repo URL, then base64 for customData.
var cloudInit = base64(replace(replace(
  loadTextContent('../vm/cloud-init.yaml'),
  '__KEY_VAULT_NAME__', kvName),
  '__REPO_SSH_URL__', repoSshUrl))

// ─────────────────────────────────────────────────────────────────────────────
// Network security groups
// ─────────────────────────────────────────────────────────────────────────────

resource nsgAppGw 'Microsoft.Network/networkSecurityGroups@2023-11-01' = {
  name: 'nsg-appgw'
  location: location
  properties: {
    securityRules: [
      {
        name: 'allow-https-in'
        properties: {
          priority: 100
          direction: 'Inbound'
          access: 'Allow'
          protocol: 'Tcp'
          sourceAddressPrefix: 'Internet'
          sourcePortRange: '*'
          destinationAddressPrefix: '*'
          destinationPortRange: '443'
        }
      }
      {
        name: 'allow-http-redirect-in'
        properties: {
          priority: 110
          direction: 'Inbound'
          access: 'Allow'
          protocol: 'Tcp'
          sourceAddressPrefix: 'Internet'
          sourcePortRange: '*'
          destinationAddressPrefix: '*'
          destinationPortRange: '80'
        }
      }
      {
        // Required for Application Gateway v2 infrastructure (NOT 0.0.0.0/0).
        name: 'allow-gwmanager-in'
        properties: {
          priority: 120
          direction: 'Inbound'
          access: 'Allow'
          protocol: 'Tcp'
          sourceAddressPrefix: 'GatewayManager'
          sourcePortRange: '*'
          destinationAddressPrefix: '*'
          destinationPortRange: '65200-65535'
        }
      }
      {
        name: 'allow-azurelb-in'
        properties: {
          priority: 130
          direction: 'Inbound'
          access: 'Allow'
          protocol: '*'
          sourceAddressPrefix: 'AzureLoadBalancer'
          sourcePortRange: '*'
          destinationAddressPrefix: '*'
          destinationPortRange: '*'
        }
      }
      {
        name: 'deny-all-in'
        properties: {
          priority: 4096
          direction: 'Inbound'
          access: 'Deny'
          protocol: '*'
          sourceAddressPrefix: '*'
          sourcePortRange: '*'
          destinationAddressPrefix: '*'
          destinationPortRange: '*'
        }
      }
    ]
  }
}

resource nsgApp 'Microsoft.Network/networkSecurityGroups@2023-11-01' = {
  name: 'nsg-app'
  location: location
  properties: {
    securityRules: [
      {
        // Application Gateway subnet → frontend container only.
        name: 'allow-appgw-to-frontend'
        properties: {
          priority: 100
          direction: 'Inbound'
          access: 'Allow'
          protocol: 'Tcp'
          sourceAddressPrefix: '10.20.1.0/24'
          sourcePortRange: '*'
          destinationAddressPrefix: '*'
          destinationPortRange: '3000'
        }
      }
      {
        name: 'allow-azurelb-in'
        properties: {
          priority: 110
          direction: 'Inbound'
          access: 'Allow'
          protocol: '*'
          sourceAddressPrefix: 'AzureLoadBalancer'
          sourcePortRange: '*'
          destinationAddressPrefix: '*'
          destinationPortRange: '*'
        }
      }
      {
        name: 'deny-ssh-in'
        properties: {
          priority: 4095
          direction: 'Inbound'
          access: 'Deny'
          protocol: 'Tcp'
          sourceAddressPrefix: '*'
          sourcePortRange: '*'
          destinationAddressPrefix: '*'
          destinationPortRange: '22'
        }
      }
      {
        name: 'deny-internet-in'
        properties: {
          priority: 4096
          direction: 'Inbound'
          access: 'Deny'
          protocol: '*'
          sourceAddressPrefix: 'Internet'
          sourcePortRange: '*'
          destinationAddressPrefix: '*'
          destinationPortRange: '*'
        }
      }
    ]
  }
}

resource nsgPe 'Microsoft.Network/networkSecurityGroups@2023-11-01' = {
  name: 'nsg-pe'
  location: location
  properties: {
    securityRules: [
      {
        name: 'allow-app-to-pe'
        properties: {
          priority: 100
          direction: 'Inbound'
          access: 'Allow'
          protocol: 'Tcp'
          sourceAddressPrefixes: [ '10.20.2.0/24', '10.20.4.0/24' ]
          sourcePortRange: '*'
          destinationAddressPrefix: '*'
          destinationPortRanges: [ '443', '5432' ]
        }
      }
      {
        name: 'deny-internet-in'
        properties: {
          priority: 4096
          direction: 'Inbound'
          access: 'Deny'
          protocol: '*'
          sourceAddressPrefix: 'Internet'
          sourcePortRange: '*'
          destinationAddressPrefix: '*'
          destinationPortRange: '*'
        }
      }
    ]
  }
}

// ─────────────────────────────────────────────────────────────────────────────
// Egress: NAT Gateway for snet-app
// ─────────────────────────────────────────────────────────────────────────────

resource natPip 'Microsoft.Network/publicIPAddresses@2023-11-01' = {
  name: 'pip-nat-${prefix}'
  location: location
  sku: { name: 'Standard' }
  properties: {
    publicIPAllocationMethod: 'Static'
  }
}

resource natGw 'Microsoft.Network/natGateways@2023-11-01' = {
  name: 'nat-${prefix}'
  location: location
  sku: { name: 'Standard' }
  properties: {
    idleTimeoutInMinutes: 10
    publicIpAddresses: [ { id: natPip.id } ]
  }
}

// ─────────────────────────────────────────────────────────────────────────────
// VNet + subnets
// ─────────────────────────────────────────────────────────────────────────────

resource vnet 'Microsoft.Network/virtualNetworks@2023-11-01' = {
  name: vnetName
  location: location
  properties: {
    addressSpace: { addressPrefixes: [ '10.20.0.0/16' ] }
    subnets: [
      {
        name: 'snet-appgw'
        properties: {
          addressPrefix: '10.20.1.0/24'
          networkSecurityGroup: { id: nsgAppGw.id }
        }
      }
      {
        name: 'snet-app'
        properties: {
          addressPrefix: '10.20.2.0/24'
          networkSecurityGroup: { id: nsgApp.id }
          natGateway: { id: natGw.id }
        }
      }
      {
        name: 'snet-pe'
        properties: {
          addressPrefix: '10.20.3.0/24'
          networkSecurityGroup: { id: nsgPe.id }
          privateEndpointNetworkPolicies: 'Disabled'
        }
      }
      {
        name: 'snet-func'
        properties: {
          addressPrefix: '10.20.4.0/24'
          delegations: [
            {
              name: 'webapp'
              properties: { serviceName: 'Microsoft.Web/serverFarms' }
            }
          ]
        }
      }
    ]
  }
}

// ─────────────────────────────────────────────────────────────────────────────
// Key Vault — RBAC, public access OFF, private endpoint
// ─────────────────────────────────────────────────────────────────────────────

resource kv 'Microsoft.KeyVault/vaults@2023-07-01' = {
  name: kvName
  location: location
  properties: {
    tenantId: subscription().tenantId
    sku: { family: 'A', name: 'standard' }
    enableRbacAuthorization: true
    publicNetworkAccess: 'Disabled'
    networkAcls: {
      bypass: 'AzureServices'
      defaultAction: 'Deny'
    }
  }
}

resource kvDnsZone 'Microsoft.Network/privateDnsZones@2020-06-01' = {
  name: 'privatelink.vaultcore.azure.net'
  location: 'global'
}

resource kvDnsLink 'Microsoft.Network/privateDnsZones/virtualNetworkLinks@2020-06-01' = {
  parent: kvDnsZone
  name: 'link-${vnetName}'
  location: 'global'
  properties: {
    registrationEnabled: false
    virtualNetwork: { id: vnet.id }
  }
}

resource kvPe 'Microsoft.Network/privateEndpoints@2023-11-01' = {
  name: 'pe-${kvName}'
  location: location
  properties: {
    subnet: { id: '${vnet.id}/subnets/snet-pe' }
    privateLinkServiceConnections: [
      {
        name: 'kv'
        properties: {
          privateLinkServiceId: kv.id
          groupIds: [ 'vault' ]
        }
      }
    ]
  }
}

resource kvPeDns 'Microsoft.Network/privateEndpoints/privateDnsZoneGroups@2023-11-01' = {
  parent: kvPe
  name: 'default'
  properties: {
    privateDnsZoneConfigs: [
      {
        name: 'kv'
        properties: { privateDnsZoneId: kvDnsZone.id }
      }
    ]
  }
}

// ─────────────────────────────────────────────────────────────────────────────
// Hardened VM — no public IP, system-assigned identity, Trusted Launch
// ─────────────────────────────────────────────────────────────────────────────

resource vmNic 'Microsoft.Network/networkInterfaces@2023-11-01' = {
  name: '${vmName}-nic'
  location: location
  properties: {
    ipConfigurations: [
      {
        name: 'ipconfig1'
        properties: {
          subnet: { id: '${vnet.id}/subnets/snet-app' }
          privateIPAllocationMethod: 'Dynamic'
          // No publicIPAddress — VM is private by construction.
        }
      }
    ]
  }
}

resource vm 'Microsoft.Compute/virtualMachines@2023-09-01' = {
  name: vmName
  location: location
  identity: { type: 'SystemAssigned' }
  properties: {
    hardwareProfile: { vmSize: 'Standard_D2s_v5' }
    osProfile: {
      computerName: vmName
      adminUsername: adminUsername
      customData: cloudInit
      linuxConfiguration: {
        disablePasswordAuthentication: true
        ssh: {
          publicKeys: [
            {
              path: '/home/${adminUsername}/.ssh/authorized_keys'
              keyData: sshPublicKey
            }
          ]
        }
      }
    }
    storageProfile: {
      imageReference: {
        publisher: 'Canonical'
        offer: '0001-com-ubuntu-server-jammy'
        sku: '22_04-lts-gen2'
        version: 'latest'
      }
      osDisk: {
        createOption: 'FromImage'
        managedDisk: { storageAccountType: 'Premium_LRS' }
      }
    }
    securityProfile: {
      securityType: 'TrustedLaunch'
      uefiSettings: { secureBootEnabled: true, vTpmEnabled: true }
    }
    networkProfile: {
      networkInterfaces: [ { id: vmNic.id } ]
    }
  }
}

// ─────────────────────────────────────────────────────────────────────────────
// Least-privilege role assignment for the VM managed identity
// ─────────────────────────────────────────────────────────────────────────────

// Key Vault Secrets User — gated: needs roleAssignments/write (admin).
// If you lack that permission, deploy with assignVmKvRole=false (default) and have
// an admin run the `az role assignment create` command printed by Provision-Aep.ps1.
resource vmKvSecrets 'Microsoft.Authorization/roleAssignments@2022-04-01' = if (assignVmKvRole) {
  name: guid(kv.id, vm.id, 'KvSecretsUser')
  scope: kv
  properties: {
    principalId: vm.identity.principalId
    principalType: 'ServicePrincipal'
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', '4633458b-17de-408a-b874-0445c86b69e6')
  }
}

// ─────────────────────────────────────────────────────────────────────────────
// Public ingress — Application Gateway WAF_v2 → frontend container on the VM
// The ONLY public IP. DNS label gives the client URL:
//   https://<frontendDnsLabel>.<region>.cloudapp.azure.com  (HTTP now; add TLS cert for 443)
// Backend pool = VM private IP : 3000 (the dashboard container).
// ─────────────────────────────────────────────────────────────────────────────

resource agwPip 'Microsoft.Network/publicIPAddresses@2023-11-01' = {
  name: 'pip-${appGwName}'
  location: location
  sku: { name: 'Standard' }
  properties: {
    publicIPAllocationMethod: 'Static'
    dnsSettings: {
      domainNameLabel: frontendDnsLabel
    }
  }
}

var agwId = resourceId('Microsoft.Network/applicationGateways', appGwName)
var agwBackendVmIp = vmNic.properties.ipConfigurations[0].properties.privateIPAddress

// Standalone WAF policy — inline webApplicationFirewallConfiguration on the
// gateway is retired; a policy resource must be attached via firewallPolicy.
resource wafPolicy 'Microsoft.Network/ApplicationGatewayWebApplicationFirewallPolicies@2023-11-01' = {
  name: 'wafpol-${prefix}'
  location: location
  properties: {
    policySettings: {
      state: 'Enabled'
      mode: 'Prevention'
      // Request body inspection disabled: App Gateway WAF does not support
      // field-level exclusions for JSON bodies (RequestBodyJsonArgNames is a
      // Front Door-only feature). LLM prompt/output content in POST bodies
      // reliably triggers OWASP rules. WAF still enforces on URL, headers,
      // and cookies. Network-layer protection is provided by NSG rules.
      requestBodyCheck: false
      maxRequestBodySizeInKb: 128
      fileUploadLimitInMb: 100
    }
    managedRules: {
      managedRuleSets: [
        {
          ruleSetType: 'OWASP'
          ruleSetVersion: '3.2'
        }
      ]
      // Exclude free-text LLM query-string fields from OWASP inspection.
      // NOTE: App Gateway WAF does not support RequestBodyJsonArgNames (that
      // is a Front Door-only feature) — JSON POST body inspection is disabled
      // via requestBodyCheck: false above instead.
      exclusions: [
        {
          matchVariable: 'RequestArgNames'
          selectorMatchOperator: 'Equals'
          selector: 'prompt'
        }
        {
          matchVariable: 'RequestArgNames'
          selectorMatchOperator: 'Equals'
          selector: 'priorOutputs'
        }
        {
          matchVariable: 'RequestArgNames'
          selectorMatchOperator: 'Equals'
          selector: 'messages'
        }
        {
          matchVariable: 'RequestArgNames'
          selectorMatchOperator: 'Equals'
          selector: 'content'
        }
      ]
    }
  }
}

resource appGw 'Microsoft.Network/applicationGateways@2023-11-01' = {
  name: appGwName
  location: location
  properties: {
    sku: {
      name: 'WAF_v2'
      tier: 'WAF_v2'
      capacity: 1
    }
    firewallPolicy: { id: wafPolicy.id }
    gatewayIPConfigurations: [
      {
        name: 'appgw-ipcfg'
        properties: {
          subnet: { id: '${vnet.id}/subnets/snet-appgw' }
        }
      }
    ]
    frontendIPConfigurations: [
      {
        name: 'appgw-feip'
        properties: {
          publicIPAddress: { id: agwPip.id }
        }
      }
    ]
    frontendPorts: [
      {
        name: 'port80'
        properties: { port: 80 }
      }
    ]
    backendAddressPools: [
      {
        name: 'vm-frontend-pool'
        properties: {
          backendAddresses: [
            { ipAddress: agwBackendVmIp }
          ]
        }
      }
    ]
    backendHttpSettingsCollection: [
      {
        name: 'frontend-http'
        properties: {
          port: 3000
          protocol: 'Http'
          cookieBasedAffinity: 'Disabled'
          requestTimeout: 120
          pickHostNameFromBackendAddress: false
          probe: { id: '${agwId}/probes/frontend-probe' }
        }
      }
    ]
    httpListeners: [
      {
        name: 'http-listener'
        properties: {
          frontendIPConfiguration: { id: '${agwId}/frontendIPConfigurations/appgw-feip' }
          frontendPort: { id: '${agwId}/frontendPorts/port80' }
          protocol: 'Http'
        }
      }
    ]
    requestRoutingRules: [
      {
        name: 'frontend-rule'
        properties: {
          ruleType: 'Basic'
          priority: 100
          httpListener: { id: '${agwId}/httpListeners/http-listener' }
          backendAddressPool: { id: '${agwId}/backendAddressPools/vm-frontend-pool' }
          backendHttpSettings: { id: '${agwId}/backendHttpSettingsCollection/frontend-http' }
        }
      }
    ]
    probes: [
      {
        name: 'frontend-probe'
        properties: {
          protocol: 'Http'
          host: agwBackendVmIp
          path: '/'
          interval: 30
          timeout: 30
          unhealthyThreshold: 3
          pickHostNameFromBackendHttpSettings: false
          match: { statusCodes: [ '200-399' ] }
        }
      }
    ]
  }
}

output vnetId string = vnet.id
output vmPrivateIp string = vmNic.properties.ipConfigurations[0].properties.privateIPAddress
output keyVaultUri string = kv.properties.vaultUri
output vmPrincipalId string = vm.identity.principalId
output frontendUrl string = 'http://${agwPip.properties.dnsSettings.fqdn}'
output appGatewayPublicIp string = agwPip.properties.ipAddress
