#requires -Version 7.2
$ErrorActionPreference = 'Stop'
try {
    $query = [Console]::In.ReadToEnd() | ConvertFrom-Json
    if ($query.arm_id -notmatch '^/subscriptions/[0-9a-f-]{36}/resourceGroups/[^/]+/providers/Microsoft\.Fabric/capacities/[a-z][a-z0-9]{2,62}$') {
        throw 'Expected an Azure Fabric capacity resource ID.'
    }
    $tenant = & az account show --query tenantId -o tsv --only-show-errors
    if ($LASTEXITCODE -ne 0 -or $tenant -ne $query.tenant_id) {
        throw 'Sign in with Azure CLI and select the target Fabric tenant.'
    }
    for ($attempt = 0; $attempt -lt 60; $attempt++) {
        $next = 'https://api.fabric.microsoft.com/v1/capacities'
        $seen = [System.Collections.Generic.HashSet[string]]::new()
        $matchesByArmId = @()
        while ($next) {
            $uri = [uri]$next
            if (!$uri.IsAbsoluteUri -or $uri.Scheme -ne 'https' -or
                $uri.Authority -ne 'api.fabric.microsoft.com' -or $uri.UserInfo -or
                $uri.Fragment -or $uri.AbsolutePath -cne '/v1/capacities' -or
                $seen.Count -ge 10000 -or !$seen.Add($next)) {
                throw 'Invalid Fabric capacity continuation URL.'
            }
            $response = & az rest --method get --url $next --resource https://api.fabric.microsoft.com --only-show-errors -o json
            if ($LASTEXITCODE -ne 0) { throw 'Could not list Fabric capacities. Check Azure CLI authentication and capacity access.' }
            $page = $response | ConvertFrom-Json
            if ($page.value -isnot [array]) { throw 'Unexpected Fabric capacity list response.' }
            $matchesByArmId += @($page.value | Where-Object { $_.azureResourceId -eq $query.arm_id })
            $next = $page.continuationUri
            if (!$next -and $page.continuationToken) { throw 'Fabric returned a continuation token without a URL.' }
        }
        if ($matchesByArmId.Count -gt 1) { throw 'More than one Fabric capacity matches the Azure resource ID.' }
        if ($matchesByArmId.Count -eq 1 -and $matchesByArmId[0].state -ceq 'Active') {
            $id = $matchesByArmId[0].id
            if ($id -notmatch '^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$') { throw 'Fabric did not return a valid GUID.' }
            @{ fabric_id = $id.ToLowerInvariant() } | ConvertTo-Json -Compress
            exit 0
        }
        if ($attempt -lt 59) { Start-Sleep -Seconds 15 }
    }
    throw "Azure capacity $($query.arm_id) is not visible and active in Fabric. Check access and status, then rerun the plan."
} catch {
    [Console]::Error.WriteLine($_.Exception.Message)
    exit 1
}
