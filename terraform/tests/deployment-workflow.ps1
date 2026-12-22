#requires -Version 7.2
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
$scratch = New-Item -ItemType Directory -Path (Join-Path ([IO.Path]::GetTempPath()) "fabric-test-$([guid]::NewGuid())")
$tenant = '11111111-1111-4111-8111-111111111111'
$existingId = '22222222-2222-4222-8222-222222222222'
$newId = '33333333-3333-4333-8333-333333333333'
$armId = '/subscriptions/44444444-4444-4444-8444-444444444444/resourceGroups/rg-test/providers/Microsoft.Fabric/capacities/contososales'

function terraform {
    $global:LASTEXITCODE = 0
    $isCapacity = $args[0] -match '[\\/]capacity$'
    $command = $args[1]
    if ($command -eq 'console') {
        return '{"sales-global-dev":"sales","sales-global-prod":"sales","it-governance-dev":"it"}' | ConvertTo-Json -Compress
    }
    $calls.Add("$isCapacity/$command")
    if ($isCapacity -and $command -eq 'show') {
        return @{resource_changes = @(@{ type = 'azurerm_fabric_capacity'; change = @{actions = @($capacityAction)} })} | ConvertTo-Json -Depth 10
    }
    if ($isCapacity -and $command -eq 'output') {
        return @{sales = $armId} | ConvertTo-Json
    }
    if ($command -in @('plan', 'apply') -and !$isCapacity) {
        $argument = @($args | Where-Object { $_ -like '-var-file=*' })[0]
        $resolved.Inputs = Get-Content -Raw -LiteralPath $argument.Substring(10) | ConvertFrom-Json -AsHashtable
    }
}

function az {
    $global:LASTEXITCODE = 0
    if ($args[0] -eq 'account') { return $tenant }
    $result = @(@{ id = $existingId; state = 'Active' })
    if ($calls.Contains('True/apply')) {
        $result += @{ id = $newId; state = 'Active'; azureResourceId = $armId }
    }
    @{value = $result} | ConvertTo-Json -Depth 10
}

function Run-Case($Manifest, [bool]$Apply, [bool]$Approve, $ExpectedError) {
    $calls.Clear()
    $resolved.Inputs = $null
    $file = Join-Path $scratch.FullName 'example.tfvars.json'
    $Manifest | ConvertTo-Json -Depth 10 | Set-Content -LiteralPath $file
    try {
        & (Join-Path $root 'Deploy.ps1') -Config $file -TenantId $tenant -Apply:$Apply `
            -ApproveCapacityCreate:$Approve -AutoApprove:$Apply
    } catch {
        if ($ExpectedError -and $_.Exception.Message -like $ExpectedError) { return }
        throw
    }
    if ($ExpectedError) { throw "Expected error: $ExpectedError" }
}

$calls = [System.Collections.Generic.List[string]]::new()
$resolved = @{}
$capacityAction = 'create'
try {
    Run-Case @{capacity_id = $existingId} $false $false $null
    if ($resolved.Inputs.capacity_id -ne $existingId -or $calls -contains 'True/plan') {
        throw 'Direct GUID deployment must bypass capacity provisioning.'
    }

    $existing = @{capacities = @{shared = @{existing_id = $existingId}}; capacity_placement = @{default = 'shared'}}
    Run-Case $existing $false $false $null
    if ($resolved.Inputs.capacity_id -ne $existingId -or $calls -contains 'True/plan') {
        throw 'Existing alias deployment must bypass capacity provisioning.'
    }

    $new = @{
        capacities = @{ sales = @{create = @{ name = 'contososales'; region = 'westeurope'; sku = 'F8'; admins = @('admin@contoso.example') }} }
        capacity_provisioning = @{subscription_id = '44444444-4444-4444-8444-444444444444'; resource_group_name = 'rg-test'}
        capacity_placement = @{ default = 'sales' }
    }
    Run-Case $new $false $false $null
    if ($calls -contains 'True/apply' -or $calls -contains 'False/plan') {
        throw 'A read-only plan must defer workspace planning until new GUIDs are available.'
    }
    Run-Case $new $true $false '*ApproveCapacityCreate*'
    if ($calls -contains 'True/apply') { throw 'Capacity creation must require explicit approval.' }
    Run-Case $new $true $true $null
    if ($resolved.Inputs.capacity_id -ne $newId -or
        $calls.IndexOf('True/apply') -ge $calls.IndexOf('False/apply')) { throw 'Capacity must be provisioned first.' }

    $new.capacities.shared = @{existing_id = $existingId}
    $new.capacity_placement = @{default = 'shared'; domains = @{sales = 'sales'}; workspaces = @{'sales-global-prod' = 'shared'}}
    Run-Case $new $true $true $null
    if ($resolved.Inputs.capacity_id -ne $existingId -or $resolved.Inputs.domain_capacity_ids.sales -ne $newId -or
        $resolved.Inputs.workspace_capacity_ids['sales-global-prod'] -ne $existingId) {
        throw 'The mixed configuration must preserve the workspace override and shared fallback.'
    }
    $new.capacity_placement.workspaces['missing-prod'] = 'sales'
    Run-Case $new $true $true '*Unknown configured workspace*'
    if ($calls -contains 'True/plan') { throw 'Invalid topology must fail before capacity planning.' }
    $new.capacity_placement.workspaces.Remove('missing-prod')
    $capacityAction = 'update'
    Run-Case $new $true $true '*other than create are blocked*'
    if ($calls -contains 'True/apply') { throw 'Capacity drift must not be updated.' }
    'Terraform capacity workflow checks passed.'
} finally {
    Remove-Item -LiteralPath $scratch.FullName -Recurse -Force
}
