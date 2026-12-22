#requires -Version 7.2
[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$Config,
    [Parameter(Mandatory)][guid]$TenantId,
    [switch]$Apply,
    [switch]$ApproveCapacityCreate,
    [switch]$AutoApprove,
    [string]$WorkspaceBackendConfig,
    [string]$CapacityBackendConfig
)

$ErrorActionPreference = 'Stop'
if (!$Apply -and ($ApproveCapacityCreate -or $AutoApprove)) { throw 'Approval switches require -Apply.' }
$workspaceRoot = $PSScriptRoot
$capacityRoot = Join-Path $workspaceRoot 'capacity'
$guidPattern = '^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$'
$capacityFields = @('capacity_id', 'domain_capacity_ids', 'workspace_capacity_ids')
$aliasFields = @('capacities', 'capacity_placement', 'capacity_provisioning')

function Invoke-Terraform([string]$Root, [string[]]$Arguments) {
    & terraform "-chdir=$Root" @Arguments
    if ($LASTEXITCODE -ne 0) { throw "Terraform $($Arguments[0]) failed in $Root (exit $LASTEXITCODE)." }
}

function Initialize-Root([string]$Root, [string]$BackendConfig) {
    $argsList = @('init', '-input=false', '-lockfile=readonly')
    if ($BackendConfig) { $argsList += "-backend-config=$((Resolve-Path -LiteralPath $BackendConfig).Path)" }
    Invoke-Terraform $Root $argsList | Out-Host
}

function Assert-Keys($Value, [string[]]$Allowed, [string[]]$Required, [string]$Label) {
    if ($Value -isnot [System.Collections.IDictionary]) { throw "$Label must be an object." }
    foreach ($key in $Value.Keys) {
        if ($key -cnotin $Allowed) { throw "$Label contains unknown key '$key'." }
    }
    foreach ($key in $Required) {
        if (!$Value.Contains($key)) { throw "$Label is missing '$key'." }
    }
}

function Get-FabricCapacities {
    $next = 'https://api.fabric.microsoft.com/v1/capacities'
    $seen = [System.Collections.Generic.HashSet[string]]::new()
    while ($next) {
        $uri = [uri]$next
        if (!$uri.IsAbsoluteUri -or $uri.Scheme -ne 'https' -or
            $uri.Authority -ne 'api.fabric.microsoft.com' -or $uri.UserInfo -or
            $uri.Fragment -or $uri.AbsolutePath -cne '/v1/capacities' -or
            $seen.Count -ge 10000 -or !$seen.Add($next)) {
            throw 'Invalid Fabric capacity continuation URL.'
        }
        $page = & az rest --method get --url $next --resource https://api.fabric.microsoft.com --only-show-errors -o json
        if ($LASTEXITCODE -ne 0) { throw 'Could not list Fabric capacities.' }
        $body = $page | ConvertFrom-Json -AsHashtable
        if ($body.value -isnot [array]) { throw 'Unexpected Fabric capacity list response.' }
        $body.value
        $next = $body.continuationUri
        if (!$next -and $body.continuationToken) { throw 'Fabric returned a continuation token without a URL.' }
    }
}

function Resolve-WorkspaceInputs($Base, $Placement, $Ids) {
    $result = @{} + $Base
    $result.capacity_id = $Ids[$Placement.default]
    $result.domain_capacity_ids = @{}
    $result.workspace_capacity_ids = @{}
    foreach ($key in $Placement.domains.Keys) { $result.domain_capacity_ids[$key] = $Ids[$Placement.domains[$key]] }
    foreach ($key in $Placement.workspaces.Keys) { $result.workspace_capacity_ids[$key] = $Ids[$Placement.workspaces[$key]] }
    $result
}

function Invoke-Workspace([string]$Inputs) {
    if ($Apply) {
        $options = @('apply', "-var-file=$Inputs")
        if ($AutoApprove) { $options += @('-auto-approve', '-input=false') }
    } else {
        $options = @('plan', '-input=false', "-var-file=$Inputs")
    }
    Invoke-Terraform $workspaceRoot $options | Out-Host
}

$configPath = (Resolve-Path -LiteralPath $Config).Path
$manifest = Get-Content -LiteralPath $configPath -Raw | ConvertFrom-Json -AsHashtable
Assert-Keys $manifest (@('organization_prefix', 'domains', 'workspace_group_ids', 'group_owner_object_ids') +
    $capacityFields + $aliasFields) @() 'configuration'
$useAliases = @($aliasFields | Where-Object { $manifest.Contains($_) }).Count -gt 0
if ($useAliases -and @($capacityFields | Where-Object { $manifest.Contains($_) }).Count) {
    throw 'Do not mix direct capacity GUIDs with capacity aliases.'
}
foreach ($root in @($workspaceRoot, $capacityRoot)) {
    $loading = @(Get-ChildItem -LiteralPath $root -File | Where-Object {
        $_.Name -match '^(terraform\.tfvars(\.json)?|.+\.auto\.tfvars(\.json)?)$'
    })
    if ($loading.Count) { throw "Move auto-loaded tfvars out of $root and pass one explicit JSON file." }
}
if ($env:TF_DATA_DIR -or @(Get-ChildItem Env: | Where-Object Name -like 'TF_CLI_ARGS*').Count) {
    throw 'Unset TF_DATA_DIR and TF_CLI_ARGS overrides for the two-root workflow.'
}

if (!$useAliases) {
    Assert-Keys $manifest @('capacity_id', 'domain_capacity_ids', 'workspace_capacity_ids',
        'organization_prefix', 'domains', 'workspace_group_ids', 'group_owner_object_ids') @('capacity_id') 'configuration'
}

$oldFabricTenant = $env:FABRIC_TENANT_ID
$oldArmTenant = $env:ARM_TENANT_ID
$env:FABRIC_TENANT_ID = $TenantId.ToString()
$env:ARM_TENANT_ID = $TenantId.ToString()
$temporary = New-Item -ItemType Directory -Path (Join-Path ([IO.Path]::GetTempPath()) "fabric-$([guid]::NewGuid())")
try {
    Initialize-Root $workspaceRoot $WorkspaceBackendConfig
    if (!$useAliases) {
        Invoke-Workspace $configPath
        return
    }

    $base = @{}
    foreach ($key in $manifest.Keys) { if ($key -cnotin $aliasFields) { $base[$key] = $manifest[$key] } }
    $catalog = $manifest.capacities
    $placement = $manifest.capacity_placement
    if ($catalog -isnot [System.Collections.IDictionary] -or !$catalog.Count) {
        throw 'capacities must be a nonempty object.'
    }
    Assert-Keys $placement @('default', 'domains', 'workspaces') @('default') 'capacity_placement'
    foreach ($field in @('domains', 'workspaces')) {
        if (!$placement.Contains($field)) { $placement[$field] = @{} }
        if ($placement[$field] -isnot [System.Collections.IDictionary]) { throw "capacity_placement.$field must be an object." }
    }
    $ids = @{}
    $creates = @{}
    foreach ($alias in $catalog.Keys) {
        if ($alias -cnotmatch '^[a-z][a-z0-9_-]{0,62}$') { throw "Invalid capacity alias '$alias'." }
        $entry = $catalog[$alias]
        Assert-Keys $entry @('existing_id', 'create') @() "capacity '$alias'"
        if ($entry.Count -ne 1) { throw "'$alias' must supply exactly one of existing_id or create." }
        if ($entry.Contains('existing_id')) {
            if ($entry.existing_id -isnot [string] -or $entry.existing_id -notmatch $guidPattern) {
                throw "'$alias' must supply a Fabric capacity GUID."
            }
            $ids[$alias] = $entry.existing_id.ToLowerInvariant()
        } else {
            Assert-Keys $entry.create @('name', 'region', 'sku', 'admins', 'tags') @('name', 'region', 'sku', 'admins') "'$alias'.create"
            $creates[$alias] = $entry.create
        }
    }
    foreach ($alias in (@($placement.default) + @($placement.domains.Values) + @($placement.workspaces.Values))) {
        if ($alias -isnot [string] -or !$catalog.Contains($alias)) { throw "Unknown capacity alias '$alias'." }
    }
    $scope = $manifest.capacity_provisioning
    if ($creates.Count) {
        Assert-Keys $scope @('subscription_id', 'resource_group_name') @('subscription_id', 'resource_group_name') 'capacity_provisioning'
        if ($scope.subscription_id -isnot [string] -or $scope.subscription_id -notmatch $guidPattern -or
            $scope.resource_group_name -isnot [string] -or
            $scope.resource_group_name -notmatch '^[a-z0-9_().-]{1,90}$' -or $scope.resource_group_name.EndsWith('.')) {
            throw 'Supply a valid Azure subscription ID and existing resource group name.'
        }
    } elseif ($manifest.Contains('capacity_provisioning')) { throw 'Omit capacity_provisioning when no capacity needs creation.' }

    # Validate topology and override keys with the actual workspace root; console does not refresh providers.
    $workspaceFile = Join-Path $temporary.FullName 'workspaces.tfvars.json'
    $placeholders = @{}
    foreach ($alias in $catalog.Keys) { $placeholders[$alias] = '00000000-0000-0000-0000-000000000001' }
    Resolve-WorkspaceInputs $base $placement $placeholders | ConvertTo-Json -Depth 50 | Set-Content -LiteralPath $workspaceFile
    $topology = 'jsonencode({for key, workspace in local.workspaces : key => workspace.domain})' |
        terraform "-chdir=$workspaceRoot" console "-var-file=$workspaceFile" -no-color
    if ($LASTEXITCODE -ne 0) { throw 'Workspace topology validation failed.' }
    $topology = $topology | ConvertFrom-Json | ConvertFrom-Json -AsHashtable
    foreach ($key in $placement.domains.Keys) {
        if ($key -cnotin $topology.Values) { throw "Unknown configured domain '$key'." }
    }
    foreach ($key in $placement.workspaces.Keys) {
        if (!$topology.Contains($key)) { throw "Unknown configured workspace '$key'." }
    }
    $effective = [ordered]@{}
    foreach ($key in ($topology.Keys | Sort-Object)) {
        $domain = $topology[$key]
        $effective[$key] = $placement.workspaces[$key] ?? $placement.domains[$domain] ?? $placement.default
    }
    foreach ($alias in $creates.Keys) {
        if ($alias -cnotin $effective.Values) { throw "New capacity '$alias' has no effective workspace." }
    }
    Write-Host 'Proposed workspace capacity aliases:'
    $effective | ConvertTo-Json | Out-Host

    $azTenant = & az account show --query tenantId -o tsv --only-show-errors
    if ($LASTEXITCODE -ne 0 -or $azTenant -ne $TenantId.ToString()) {
        throw 'Azure CLI must be signed into the target Fabric tenant.'
    }
    $requiredExisting = @($effective.Values | Sort-Object -Unique | Where-Object { $ids.ContainsKey($_) })
    if ($requiredExisting.Count) {
        $visible = @(Get-FabricCapacities)
        foreach ($alias in $requiredExisting) {
            if (@($visible | Where-Object { $_.id -eq $ids[$alias] -and $_.state -ceq 'Active' }).Count -ne 1) {
                throw "Existing capacity '$alias' must be visible and Active."
            }
        }
    }
    if ($creates.Count) {
        $subscriptionTenant = & az account show --subscription $scope.subscription_id --query tenantId -o tsv --only-show-errors
        if ($LASTEXITCODE -ne 0 -or $subscriptionTenant -ne $TenantId.ToString()) {
            throw 'The target Azure subscription must belong to the Fabric tenant.'
        }
        $scope.tenant_id = $TenantId.ToString()
        $capacityFile = Join-Path $temporary.FullName 'capacities.tfvars.json'
        $capacityPlan = Join-Path $temporary.FullName 'capacities.tfplan'
        @{ capacity_provisioning = $scope; creates = $creates } | ConvertTo-Json -Depth 50 | Set-Content -LiteralPath $capacityFile
        Initialize-Root $capacityRoot $CapacityBackendConfig
        Invoke-Terraform $capacityRoot @('plan', '-input=false', "-var-file=$capacityFile", "-out=$capacityPlan") | Out-Host
        $planned = Invoke-Terraform $capacityRoot @('show', '-json', $capacityPlan) | ConvertFrom-Json -AsHashtable
        $changes = @($planned.resource_changes | Where-Object { $_.type -eq 'azurerm_fabric_capacity' })
        if (@($changes | Where-Object { ($_.change.actions -join ',') -cnotin @('no-op', 'create') }).Count) {
            throw 'Capacity changes other than create are blocked; review drift or retirement separately.'
        }
        $purchases = @($changes | Where-Object { $_.change.actions -contains 'create' }).Count
        if (!$Apply -and $purchases) {
            Write-Host 'Workspace plan deferred: new capacity GUIDs are not available until capacity apply.'
            return
        }
        if ($purchases -and !$ApproveCapacityCreate) {
            throw 'Review the capacity plan, then pass -ApproveCapacityCreate with -Apply.'
        }
        if ($Apply) { Invoke-Terraform $capacityRoot @('apply', '-input=false', $capacityPlan) | Out-Host }
        $armIds = Invoke-Terraform $capacityRoot @('output', '-json', 'capacity_arm_ids') | ConvertFrom-Json -AsHashtable
        $pending = @($creates.Keys)
        $attempts = if ($Apply) { 60 } else { 1 }
        for ($i = 0; $i -lt $attempts -and $pending.Count; $i++) {
            $visible = @(Get-FabricCapacities)
            foreach ($alias in $pending) {
                if (!$armIds[$alias]) { throw "Missing Azure resource ID for '$alias' in capacity state." }
                $matching = @($visible | Where-Object { $_.azureResourceId -eq $armIds[$alias] })
                if ($matching.Count -gt 1) { throw "Ambiguous Fabric capacity for '$alias'." }
                if ($matching.Count -eq 1 -and $matching[0].state -ceq 'Active') {
                    if ($matching[0].id -notmatch $guidPattern) { throw "Invalid Fabric GUID for '$alias'." }
                    $ids[$alias] = $matching[0].id.ToLowerInvariant()
                }
            }
            $pending = @($pending | Where-Object { !$ids.ContainsKey($_) })
            if ($pending.Count -and $i + 1 -lt $attempts) { Start-Sleep -Seconds 15 }
        }
        if ($pending.Count) { throw "Capacities not visible and active: $($pending -join ', '). Rerun after checking Azure/Fabric." }
    }
    Resolve-WorkspaceInputs $base $placement $ids | ConvertTo-Json -Depth 50 | Set-Content -LiteralPath $workspaceFile
    Invoke-Workspace $workspaceFile
} finally {
    $env:FABRIC_TENANT_ID = $oldFabricTenant
    $env:ARM_TENANT_ID = $oldArmTenant
    Remove-Item -LiteralPath $temporary.FullName -Recurse -Force
}
