param([string]$PiUser = 'robot', [string]$ProbeFile = 'pi3_camera_probe.py', [string]$ReportName = 'pi3-camera-probe', [switch]$AsAdmin)
$ErrorActionPreference = 'Continue'
$taskRoot = Split-Path -Parent $PSScriptRoot
$reportFolder = Join-Path $taskRoot 'review'
$reportPath = Join-Path $reportFolder ($ReportName + '.json')
$statusPath = Join-Path $reportFolder ($ReportName + '-status.json')
$probePath = Join-Path $PSScriptRoot $ProbeFile
$utf8 = New-Object System.Text.UTF8Encoding($false)
$sshExe = 'C:\Windows\System32\OpenSSH\ssh.exe'
if ($PiUser -notmatch '^[A-Za-z0-9_.-]+$') { throw 'Invalid SSH username' }
if ($ProbeFile -notmatch '^[A-Za-z0-9_.-]+\.py$' -or $ReportName -notmatch '^[A-Za-z0-9_.-]+$') { throw 'Invalid probe filename' }
if (-not (Test-Path -LiteralPath $reportFolder)) { New-Item -ItemType Directory -Path $reportFolder | Out-Null }
try { $Host.UI.RawUI.WindowTitle = 'Garage Pi 3 - SSH sign-in' } catch {}
Write-Host "Connecting as $PiUser@192.168.1.47 (pi3-robot)." -ForegroundColor Cyan
Write-Host 'Enter the Pi SSH password below. SSH hides the characters.'
Write-Host 'After login, the model and camera checks run automatically; one test image is taken if a supported camera tool is installed.'
Write-Host 'This check does not install software, change services, or move robot hardware.'
$encoded = [Convert]::ToBase64String([IO.File]::ReadAllBytes($probePath))
$pythonRunner = if ($AsAdmin) { 'sudo -n python3 -' } else { 'python3 -' }
$remoteCommand = "printf %s '$encoded' | base64 -d | $pythonRunner"
[IO.File]::WriteAllText($statusPath, (@{state='waiting_for_login';user=$PiUser;host='192.168.1.47'} | ConvertTo-Json), $utf8)
$lines = & $sshExe -o StrictHostKeyChecking=yes -o ConnectTimeout=8 -o NumberOfPasswordPrompts=1 "${PiUser}@192.168.1.47" $remoteCommand
$sshExit = $LASTEXITCODE
[IO.File]::WriteAllText($reportPath, ($lines -join [Environment]::NewLine), $utf8)
$state = if ($sshExit -eq 0) {'completed'} else {'ssh_failed'}
[IO.File]::WriteAllText($statusPath, (@{state=$state;ssh_exit_code=$sshExit;user=$PiUser;host='192.168.1.47';report=$reportPath} | ConvertTo-Json), $utf8)
if ($sshExit -eq 0) {
    try {
        $probe = Get-Content -LiteralPath $reportPath -Raw | ConvertFrom-Json
        if ($probe.hostname) {
            Write-Host "Connected to $($probe.hostname): $($probe.model)" -ForegroundColor Green
        } else {
            Write-Host 'SSH check completed.' -ForegroundColor Green
        }
        Write-Host "Camera checks saved to $reportPath"
        Write-Host 'You can return to Codex now.'
    } catch { Write-Host "SSH finished; output saved to $reportPath" }
} else {
    Write-Host "SSH did not complete (exit $sshExit). No camera result yet." -ForegroundColor Yellow
}
