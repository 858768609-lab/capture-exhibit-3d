param(
    [Parameter(Mandatory)]
    [ValidateSet('Hold', 'Restore', 'Status')]
    [string]$Action,
    [Parameter(Mandatory)]
    [string]$State
)

$ErrorActionPreference = 'Stop'
$stateFile = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($State)

function Invoke-PowerConfig {
    param([string[]]$PowerArguments)
    $result = & powercfg.exe @PowerArguments
    if ($LASTEXITCODE -ne 0) {
        throw "powercfg failed ($LASTEXITCODE): $($PowerArguments -join ' ')"
    }
    return $result
}

function Get-ActivePlan {
    $result = Invoke-PowerConfig @('/GETACTIVESCHEME')
    $match = [regex]::Match(($result -join "`n"), '[\da-fA-F]{8}(?:-[\da-fA-F]{4}){3}-[\da-fA-F]{12}')
    if (!$match.Success) { throw 'Cannot identify the active power plan.' }
    return $match.Value
}

function Get-DisplayTimeout {
    param([string]$Plan)
    $result = Invoke-PowerConfig @('/QUERY', $Plan, 'SUB_VIDEO', 'VIDEOIDLE')
    $matches = [regex]::Matches(($result -join "`n"), '(?m)(0x[0-9a-fA-F]{8})\s*$')
    if ($matches.Count -lt 2) { throw 'Cannot read the AC/DC display timeout values.' }
    return [pscustomobject]@{
        Plan = $Plan
        AC = [Convert]::ToUInt32($matches[$matches.Count - 2].Value.Trim().Substring(2), 16)
        DC = [Convert]::ToUInt32($matches[$matches.Count - 1].Value.Trim().Substring(2), 16)
    }
}

function Set-DisplayTimeout {
    param([string]$Plan, [uint32]$AC, [uint32]$DC)
    Invoke-PowerConfig @('/SETACVALUEINDEX', $Plan, 'SUB_VIDEO', 'VIDEOIDLE', "$AC") | Out-Null
    Invoke-PowerConfig @('/SETDCVALUEINDEX', $Plan, 'SUB_VIDEO', 'VIDEOIDLE', "$DC") | Out-Null
    if ((Get-ActivePlan) -eq $Plan) {
        Invoke-PowerConfig @('/SETACTIVE', $Plan) | Out-Null
    }
    $check = Get-DisplayTimeout $Plan
    if ($check.AC -ne $AC -or $check.DC -ne $DC) { throw 'Display timeout verification failed.' }
    return $check
}

function Read-State {
    $record = Get-Content -Raw -Encoding UTF8 -LiteralPath $stateFile | ConvertFrom-Json
    if (!$record.PSObject.Properties['AC'] -or !$record.PSObject.Properties['DC']) {
        throw 'The state file lacks the captured AC/DC timeouts.'
    }
    $record.Plan = ([guid]$record.Plan).ToString()
    return $record
}

if ($Action -eq 'Status') {
    if (Test-Path -LiteralPath $stateFile) { Get-DisplayTimeout (Read-State).Plan }
    else { Get-DisplayTimeout (Get-ActivePlan) }
    exit
}

if ($Action -eq 'Hold') {
    if (Test-Path -LiteralPath $stateFile) { throw 'A saved power state already exists. Restore it before starting another run.' }
    $original = Get-DisplayTimeout (Get-ActivePlan)
    $file = [IO.File]::Open($stateFile, [IO.FileMode]::CreateNew, [IO.FileAccess]::Write)
    try {
        $encoded = [Text.Encoding]::UTF8.GetBytes(($original | ConvertTo-Json -Compress))
        $file.Write($encoded, 0, $encoded.Length)
        $file.Flush($true)
    } finally {
        $file.Dispose()
    }
    try {
        Set-DisplayTimeout $original.Plan 0 0
    } catch {
        Set-DisplayTimeout $original.Plan $original.AC $original.DC | Out-Null
        Remove-Item -LiteralPath $stateFile
        throw
    }
} else {
    $original = Read-State
    Set-DisplayTimeout $original.Plan $original.AC $original.DC
    Remove-Item -LiteralPath $stateFile
}
