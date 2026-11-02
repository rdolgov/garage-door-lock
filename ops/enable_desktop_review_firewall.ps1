#Requires -RunAsAdministrator
param([ValidateRange(1024,65535)][int]$ReviewPort = 8766)
$ErrorActionPreference = 'Stop'
$projectRoot = [IO.Path]::GetFullPath((Split-Path -Parent $PSScriptRoot))
$reportDirectory = Join-Path $projectRoot 'data\desktop-review'
$resultPath = Join-Path $reportDirectory 'firewall-result.json'
$modifiedBlocks = @()
$createdRules = @()
$verifiedRules = @()
$result = @{ all_checks_passed=$false; port=$ReviewPort; changed_rules=@() }
try {
    $health = Invoke-RestMethod -Uri "http://127.0.0.1:$ReviewPort/api/health" -TimeoutSec 5
    if ($health.app -ne 'garage-desktop-review' -or $health.project_root -ne $projectRoot -or $health.access_mode -ne 'lan') {
        throw 'This project must already be serving its verified LAN configuration.'
    }
    $config = Get-Content -LiteralPath (Join-Path $reportDirectory 'network.json') -Raw | ConvertFrom-Json
    $profile = Get-NetConnectionProfile -InterfaceAlias $config.interface_alias
    if ($profile.NetworkCategory -ne 'Private') { throw 'The configured home adapter is not Private.' }
    $lanIp = ([uri]$health.lan_url).Host
    $address = @(Get-NetIPAddress -InterfaceAlias $config.interface_alias -AddressFamily IPv4 | Where-Object { $_.IPAddress -eq $lanIp })
    if ($address.Count -ne 1) { throw 'The advertised LAN address is not on the configured adapter.' }
    $runtimePath = (Get-Process -Id $health.pid).Path
    if ((Split-Path -Leaf $runtimePath) -ne 'python.exe') { throw 'Unexpected review runtime.' }
    $runtimeDirectory = Get-Item -LiteralPath (Split-Path -Parent $runtimePath)
    $programs = @($runtimePath)
    if ($runtimeDirectory.LinkType -eq 'Junction') { $programs += Join-Path @($runtimeDirectory.Target)[0] 'python.exe' }
    $programs = @($programs | Sort-Object -Unique)
    # Calculate the exact subnet with the same validated implementation as the server.
    $pythonPath = Join-Path $projectRoot '.venv\Scripts\python.exe'
    Push-Location $projectRoot
    try { $subnet = & $pythonPath -c 'from desktop_review.server import home_interface; import sys; print(home_interface(sys.argv[1]).network)' "$lanIp/$($address[0].PrefixLength)" }
    finally { Pop-Location }
    if ($LASTEXITCODE -ne 0 -or -not $subnet) { throw 'Home-subnet validation failed.' }
    $blockRules = @(Get-NetFirewallApplicationFilter | Where-Object { $programs -contains $_.Program } | Get-NetFirewallRule | Where-Object {
        $_.Enabled -eq 'True' -and $_.Direction -eq 'Inbound' -and $_.Action -eq 'Block' -and $_.Profile.ToString() -eq 'Private'
    })
    $otherPorts = @("1-$($ReviewPort-1)")
    if ($ReviewPort -lt 65535) { $otherPorts += "$($ReviewPort+1)-65535" }
    $backup = @()
    foreach ($rule in $blockRules) {
        $filter = $rule | Get-NetFirewallPortFilter
        if ($filter.Protocol.ToString() -ne 'TCP') { continue }
        if ((@($filter.LocalPort) -join ',') -eq ($otherPorts -join ',')) { continue }
        if (@($filter.LocalPort).Count -ne 1 -or $filter.LocalPort -ne 'Any') {
            throw 'A custom Python block rule needs manual review; no exception was applied.'
        }
        $backup += @{ name=$rule.Name; local_ports=@($filter.LocalPort); program=($rule | Get-NetFirewallApplicationFilter).Program }
    }
    $backupPath = Join-Path $reportDirectory 'firewall-before.json'
    if (-not (Test-Path -LiteralPath $backupPath)) { $backup | ConvertTo-Json -Depth 5 | Set-Content -LiteralPath $backupPath -Encoding utf8 }
    # Keep existing Python blocks on every other TCP port. The new allow is
    # restricted to this port, executable, desktop IP, subnet and Private profile.
    foreach ($entry in $backup) {
        Set-NetFirewallRule -Name $entry.name -Protocol TCP -LocalPort $otherPorts | Out-Null
        $modifiedBlocks += $entry
    }
    $index = 0
    foreach ($program in $programs) {
        $index++
        $name = "GarageDesktopReview-$ReviewPort-$index"
        $existing = Get-NetFirewallRule -Name $name -ErrorAction SilentlyContinue
        if ($existing) {
            $existingPort = $existing | Get-NetFirewallPortFilter
            $existingAddress = $existing | Get-NetFirewallAddressFilter
            $existingProgram = ($existing | Get-NetFirewallApplicationFilter).Program
            if ($existing.Group -ne 'Garage Desktop Review' -or $existing.Description -ne "Desktop review: $projectRoot" `
                -or $existing.Action -ne 'Allow' -or $existing.Profile.ToString() -ne 'Private' -or $existing.Enabled -ne 'True' `
                -or $existingPort.Protocol -ne 'TCP' -or $existingPort.LocalPort -ne [string]$ReviewPort `
                -or $existingAddress.LocalAddress -notcontains $lanIp -or $existingAddress.RemoteAddress -notcontains $subnet `
                -or $existingProgram -ne $program) { throw "Rule $name differs; inspect it instead of overwriting it." }
            $verifiedRules += $name
            continue
        }
        New-NetFirewallRule -Name $name -DisplayName "Garage review $ReviewPort (home subnet)" -Group 'Garage Desktop Review' `
            -Description "Desktop review: $projectRoot" `
            -Direction Inbound -Action Allow -Enabled True -Profile Private -Protocol TCP -LocalPort $ReviewPort `
            -LocalAddress $lanIp -RemoteAddress $subnet -Program $program | Out-Null
        $createdRules += $name
    }
    $result.all_checks_passed = $true
    $result.url = $health.lan_url
    $result.remote_subnet = $subnet
    $result.changed_rules = $createdRules
    $result.verified_existing_rules = $verifiedRules
    $result.adjusted_blocks = @($modifiedBlocks | ForEach-Object { $_.name })
} catch {
    $result.error = $_.Exception.Message
    foreach ($name in $createdRules) { Remove-NetFirewallRule -Name $name -ErrorAction SilentlyContinue }
    foreach ($entry in $modifiedBlocks) { Set-NetFirewallRule -Name $entry.name -Protocol TCP -LocalPort $entry.local_ports -ErrorAction SilentlyContinue | Out-Null }
} finally {
    $result | ConvertTo-Json -Depth 6 | Set-Content -LiteralPath $resultPath -Encoding utf8
}
if (-not $result.all_checks_passed) { throw $result.error }
