param(
    [ValidateRange(1024,65535)][int]$ReviewPort = 8766,
    [switch]$Restart,
    [switch]$Open
)
$ErrorActionPreference = 'Stop'
$projectRoot = [IO.Path]::GetFullPath((Split-Path -Parent $PSScriptRoot))
$pythonPath = Join-Path $projectRoot '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $pythonPath)) { throw 'Project Python environment is missing.' }
$baseUrl = "http://127.0.0.1:$ReviewPort"
$hashProvider = [Security.Cryptography.SHA256]::Create()
try {
    $normalizedRoot = $projectRoot.Replace('\','/').ToLowerInvariant()
    $projectHash = [BitConverter]::ToString($hashProvider.ComputeHash([Text.Encoding]::UTF8.GetBytes($normalizedRoot))).Replace('-','').ToLowerInvariant()
} finally { $hashProvider.Dispose() }
function Get-ReviewHealth {
    try { return Invoke-RestMethod -Uri "$baseUrl/api/health" -TimeoutSec 2 }
    catch { return $null }
}
$existing = Get-ReviewHealth
if ($existing -and ($existing.app -ne 'garage-desktop-review' -or $existing.project_hash -ne $projectHash)) {
    throw "Port $ReviewPort belongs to another application or project. Nothing was stopped."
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
    $dataPath = Join-Path $projectRoot 'data\desktop-review'
    $null = New-Item -ItemType Directory -Path $dataPath -Force
    $arguments = @('-m','desktop_review.server','--project-root',('"'+$projectRoot+'"'),'--port',[string]$ReviewPort)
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
if ($Open) { Start-Process $baseUrl }
[PSCustomObject]@{ url=$baseUrl; pid=$existing.pid; project=$projectRoot; local_only=$true }
