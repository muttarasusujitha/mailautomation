targetScope = 'resourceGroup'

@description('Object ID of the TrainerSync cloud-verifier managed identity or service principal.')
param verifierPrincipalObjectId string

@description('Azure Reader built-in role definition ID. Use Cost Management Reader separately only if cost checks are required.')
param readerRoleDefinitionId string = subscriptionResourceId('Microsoft.Authorization/roleDefinitions', 'acdd72a7-3385-48ef-bd42-f606fba81ae7')

@description('Also grant Cost Management Reader at this resource group if an assessment contains a cost-budget check.')
param enableCostChecks bool = false

resource learnerResourceGroupReader 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(resourceGroup().id, verifierPrincipalObjectId, readerRoleDefinitionId)
  properties: {
    principalId: verifierPrincipalObjectId
    principalType: 'ServicePrincipal'
    roleDefinitionId: readerRoleDefinitionId
  }
}

resource learnerResourceGroupCostReader 'Microsoft.Authorization/roleAssignments@2022-04-01' = if (enableCostChecks) {
  name: guid(resourceGroup().id, verifierPrincipalObjectId, 'cost-management-reader')
  properties: {
    principalId: verifierPrincipalObjectId
    principalType: 'ServicePrincipal'
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', '72fafb9e-0641-4937-9268-a91bfd8191a3')
  }
}

output scope string = resourceGroup().id
output roleAssignmentId string = learnerResourceGroupReader.id
