#requires -Version 7.2
$ErrorActionPreference = 'Stop'
$tenant = '11111111-1111-4111-8111-111111111111'
$armId = "/subscriptions/$tenant/resourceGroups/rg-fabric/providers/Microsoft.Fabric/capacities/contososales"
$guid = '22222222-2222-4222-8222-222222222222'
$calls = @{ list = 0; sleeps = 0 }

function az {
    if ($args[0] -eq 'account') {
        $global:LASTEXITCODE = 0
        return $tenant
    }
    if ($args[0] -ne 'rest' -or $args[2] -ne 'get') { throw 'Unexpected Azure CLI call.' }
    $calls.list++
    $global:LASTEXITCODE = 0
    switch ($calls.list) {
        1 {
            $page = @{
                value = @(@{ azureResourceId = $armId.Replace('rg-fabric', 'rg-other'); displayName = 'contososales'; state = 'Active'; id = $tenant })
                continuationUri = 'https://api.fabric.microsoft.com/v1/capacities?continuationToken=next'
            }
        }
        2 {
            if ($args -notcontains 'https://api.fabric.microsoft.com/v1/capacities?continuationToken=next') { throw 'Expected the continuation URL.' }
            $page = @{ value = @(@{ azureResourceId = $armId; state = 'Provisioning'; id = $guid }) }
        }
        3 {
            if ($calls.sleeps -ne 1) { throw 'Expected a retry after the non-active match.' }
            $page = @{ value = @(@{ azureResourceId = $armId.ToUpperInvariant(); state = 'Active'; id = $guid }) }
        }
        default { throw 'Unexpected capacity lookup.' }
    }
    $page | ConvertTo-Json -Depth 4 -Compress
}

function Start-Sleep {
    param([int]$Seconds)
    if ($Seconds -ne 15) { throw 'Unexpected retry interval.' }
    $calls.sleeps++
}

$originalInput = [Console]::In
try {
    $query = @{ arm_id = $armId; tenant_id = $tenant } | ConvertTo-Json -Compress
    [Console]::SetIn([System.IO.StringReader]::new($query))
    $result = & (Join-Path $PSScriptRoot '..\Resolve-FabricCapacity.ps1') | ConvertFrom-Json
    if ($LASTEXITCODE -ne 0 -or $result.fabric_id -ne $guid -or $calls.list -ne 3) {
        throw "Unexpected resolver result: exit=$LASTEXITCODE id=$($result.fabric_id) list calls=$($calls.list)."
    }
} finally {
    [Console]::SetIn($originalInput)
}
