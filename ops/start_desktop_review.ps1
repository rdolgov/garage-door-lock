param(
    [ValidateRange(1024,65535)][int]$ReviewPort = 8766,
    [switch]$Lan,
    [switch]$LoopbackOnly,
    [switch]$Restart,
    [switch]$Open
)
$ErrorActionPreference = 'Stop'
if ($Lan -and $LoopbackOnly) { throw 'Choose -Lan or -LoopbackOnly.' }
$projectRoot = [IO.Path]::GetFullPath((Split-Path -Parent $PSScriptRoot))
$pythonPath = Join-Path $projectRoot '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $pythonPath)) { throw 'Project Python environment is missing.' }
$baseUrl = "http://127.0.0.1:$ReviewPort"
$hashProvider = [Security.Cryptography.SHA256]::Create()
try {
    $normalizedRoot = $projectRoot.Replace('\','/').ToLowerInvariant()
    $projectHash = [BitConverter]::ToString($hashProvider.ComputeHash([Text.Encoding]::UTF8.GetBytes($normalizedRoot))).Replace('-','').ToLowerInvariant()
} finally { $hashProvider.Dispose() }
$dataPath = Join-Path $projectRoot 'data\desktop-review'
$networkPath = Join-Path $dataPath 'network.json'
$networkConfig = if (Test-Path -LiteralPath $networkPath) { Get-Content -LiteralPath $networkPath -Raw | ConvertFrom-Json } else { $null }
$lanEnabled = $Lan -or ($networkConfig -and $networkConfig.lan_enabled -eq $true -and -not $LoopbackOnly)
$lanCidr = $null
$lanUrl = $null
$interfaceAlias = $null
if ($lanEnabled) {
    $interfaceAlias = if ($networkConfig.interface_alias) { $networkConfig.interface_alias } else {
        $connections = @(Get-NetIPConfiguration | Where-Object { $_.IPv4DefaultGateway -and $_.NetAdapter.Status -eq 'Up' })
        if ($connections.Count -ne 1) { throw 'Cannot select one home-network adapter. Configure data\desktop-review\network.json with its interface_alias.' }
        $connections[0].InterfaceAlias
    }
    $profiles = @(Get-NetConnectionProfile -InterfaceAlias $interfaceAlias)
    if (-not ($profiles | Where-Object { $_.NetworkCategory -eq 'Private' })) { throw "LAN review requires the existing Private home-network profile on $interfaceAlias." }
    $addresses = @(Get-NetIPAddress -InterfaceAlias $interfaceAlias -AddressFamily IPv4 | Where-Object {
        $_.AddressState -eq 'Preferred' -and $_.IPAddress -match '^(10\.|192\.168\.|172\.(1[6-9]|2[0-9]|3[01])\.)'
    })
    if ($addresses.Count -ne 1) { throw "Cannot select one private IPv4 address on $interfaceAlias." }
    $lanCidr = "$($addresses[0].IPAddress)/$($addresses[0].PrefixLength)"
    $lanUrl = "http://$($addresses[0].IPAddress):$ReviewPort/"
}
$desiredAccess = if ($lanEnabled) { 'lan' } else { 'loopback' }
function Get-ReviewHealth {
    try { return Invoke-RestMethod -Uri "$baseUrl/api/health" -TimeoutSec 2 }
    catch { return $null }
}
$existing = Get-ReviewHealth
if ($existing -and ($existing.app -ne 'garage-desktop-review' -or $existing.project_hash -ne $projectHash)) {
    throw "Port $ReviewPort belongs to another application or project. Nothing was stopped."
}
if ($existing) {
    $existingAccess = if ($existing.access_mode) { $existing.access_mode } else { 'loopback' }
    if ($existingAccess -ne $desiredAccess -or ($lanEnabled -and $existing.lan_url -ne $lanUrl)) { $Restart = $true }
}
if ($existing -and $Restart) {
    $summary = Invoke-RestMethod -Uri "$baseUrl/api/summary" -TimeoutSec 5
    $null = Invoke-RestMethod -Uri "$baseUrl/api/shutdown" -Method Post -ContentType 'application/json' -Body '{}' -Headers @{'X-CSRF-Token'=$summary.csrf_token} -TimeoutSec 5
    for ($attempt=0; $attempt -lt 30; $attempt++) {
        if (-not (Get-ReviewHealth)) { break }
        Start-Sleep -Milliseconds 250
    }
    if (Get-ReviewHealth) { throw 'The existing dashboard did not close normally. It was not force-stopped.' }
    $existing = $null
}
if (-not $existing) {
    $null = New-Item -ItemType Directory -Path $dataPath -Force
    $arguments = @('-m','desktop_review.server','--project-root',('"'+$projectRoot+'"'),'--port',[string]$ReviewPort)
    if ($lanEnabled) { $arguments += @('--lan-address',$lanCidr) }
    $reviewProcess = Start-Process -FilePath $pythonPath -ArgumentList $arguments -WorkingDirectory $projectRoot -WindowStyle Hidden -RedirectStandardOutput (Join-Path $dataPath 'server.stdout.log') -RedirectStandardError (Join-Path $dataPath 'server.stderr.log') -PassThru
    for ($attempt=0; $attempt -lt 30; $attempt++) {
        Start-Sleep -Milliseconds 300
        $existing = Get-ReviewHealth
        if ($existing) { break }
        if ($reviewProcess.HasExited) { throw "Dashboard exited. Check $dataPath\server.stderr.log" }
    }
    if (-not $existing) { throw 'Dashboard startup did not complete. Check the local server log.' }
    if ($existing.app -ne 'garage-desktop-review' -or $existing.project_hash -ne $projectHash) {
        throw 'Dashboard ownership check failed; another service may have claimed the port.'
    }
}
if ($existing.access_mode -and $existing.access_mode -ne $desiredAccess) { throw 'The review server started with an unexpected access mode.' }
if ($lanEnabled -and $existing.lan_url -ne $lanUrl) { throw 'The review server did not enable the requested LAN address.' }
$null = New-Item -ItemType Directory -Path $dataPath -Force
$networkTemporary = $networkPath + '.tmp'
@{lan_enabled=[bool]$lanEnabled; interface_alias=$interfaceAlias} | ConvertTo-Json | Set-Content -LiteralPath $networkTemporary -Encoding utf8
Move-Item -LiteralPath $networkTemporary -Destination $networkPath -Force
if ($Open) { Start-Process $baseUrl }
[PSCustomObject]@{ url=$baseUrl; lan_url=$lanUrl; pid=$existing.pid; project=$projectRoot; local_only=(-not $lanEnabled) }
