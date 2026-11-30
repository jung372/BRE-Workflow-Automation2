$ErrorActionPreference = 'Stop'
if ($env:COMPUTERNAME -ne 'DESKTOP-EVU6USL' -or $env:NEWS_REPORT_MODE -ne 'diagnose' -or
    $env:NEWS_REPORT_DATE -ne '2026-11-30') {
    throw 'Unexpected server or operation'
}

function Invoke-Wsl([string]$Arguments, [int]$Timeout = 25, [string]$InputText = '') {
    $info = [System.Diagnostics.ProcessStartInfo]::new()
    $info.FileName = 'wsl.exe'
    $info.Arguments = $Arguments
    $info.UseShellExecute = $false
    $info.CreateNoWindow = $true
    $info.RedirectStandardInput = $true
    $info.RedirectStandardOutput = $true
    $info.RedirectStandardError = $true
    $process = [System.Diagnostics.Process]::Start($info)
    try {
        $stdout = $process.StandardOutput.ReadToEndAsync()
        $stderr = $process.StandardError.ReadToEndAsync()
        if ($InputText) { $process.StandardInput.Write($InputText) }
        $process.StandardInput.Close()
        if (!$process.WaitForExit($Timeout * 1000)) {
            $process.Kill()
            return @{ code = -1; text = ''; ioError = $false; reason = 'TIMEOUT' }
        }
        $output = $stdout.GetAwaiter().GetResult() -replace '\x00', ''
        $errorText = $stderr.GetAwaiter().GetResult() -replace '\x00', ''
        $reason = [regex]::Match($errorText + $output, '(?i)Wsl(?:/[A-Za-z0-9_]+)+|0x[0-9a-f]{8}').Value
        return @{ code = $process.ExitCode; text = $output.Trim(); reason = $reason; ioError = (
            $errorText -match 'I/O error|Input/output error|(?:getpwnam|getpwuid)\([^)]*\) failed 5'
        ) }
    } finally { $process.Dispose() }
}

$distro = 'Ubuntu-24.04'
$prefix = "-d $distro --exec"
$volume = Get-Volume -DriveLetter C
Write-Output ("HOST_C_FREE_GIB={0:N1}" -f ($volume.SizeRemaining / 1GB))
$list = Invoke-Wsl '--list --verbose' 15
$registered = $list.text -split "`n" | Where-Object { $_ -match '\bUbuntu-24\.04\s+(Running|Stopped|Installing|Uninstalling)\s+[12]\s*$' } | Select-Object -First 1
if ($registered -match '\b(Running|Stopped|Installing|Uninstalling)\s+[12]\s*$') { Write-Output ('WSL_REGISTERED_STATE=' + $Matches[1]) }
$probe = Invoke-Wsl "$prefix /usr/bin/id -u" 75
Write-Output "WSL_PROBE_CODE=$($probe.code) IO_ERROR=$($probe.ioError) REASON=$($probe.reason)"
if ($probe.code -ne 0) {
    $systemProbe = Invoke-Wsl "--system -d $distro --exec df -Pk /mnt/wslg/distro" 40
    Write-Output "WSL_SYSTEM_PROBE_CODE=$($systemProbe.code) IO_ERROR=$($systemProbe.ioError) REASON=$($systemProbe.reason)"
    throw 'WSL_DISTRO_STILL_UNAVAILABLE'
}
$disk = Invoke-Wsl "$prefix df -Pk /" 15
$distroRoot = $disk.text -split "`n" | Where-Object { $_ -match '^\S+\s+\d+\s+\d+\s+\d+\s+\d+%\s+/\s*$' } |
    Select-Object -First 1
if ($distroRoot) { Write-Output ("WSL_ROOT_CAPACITY=" + (($distroRoot.Trim() -split '\s+' | Select-Object -Skip 1 -First 4) -join ' ')) }

$supervisor = Get-ScheduledTask -TaskName 'Personal n8n Supervisor'
if ($supervisor.State -ne 'Running') {
    Start-ScheduledTask -TaskName $supervisor.TaskName
}

$containers = @('n8n-personal-postgres-1', 'n8n-personal-n8n-runner-1', 'n8n-personal-n8n-1',
    'bre-wind-news-news-service-1', 'bre-solar-news-solar-news-service-1')
for ($attempt = 0; $attempt -lt 4; $attempt++) {
    $status = Invoke-Wsl "$prefix docker inspect --format `"{{.Name}} {{.State.Status}} {{if .State.Health}}{{.State.Health.Status}}{{end}}`" $($containers -join ' ')" 12
    if ($status.code -eq 0 -and $status.text -notmatch '(?m) (exited|created|restarting|dead|unhealthy|starting)\b') { break }
    Start-Sleep -Seconds 4
}
if ($status.code -ne 0) { throw 'WSL_DOCKER_STATUS_UNAVAILABLE' }
Write-Output $status.text
if ($status.text -match '(?m) (exited|created|restarting|dead|unhealthy|starting)\b') {
    Write-Output 'WSL_DOCKER_SERVICES_WARMING_UP'
}

$briefingProbe = Get-Content -LiteralPath (Join-Path $PSScriptRoot 'probe_morning.py') -Raw
foreach ($industry in @('solar', 'wind')) {
    $container = if ($industry -eq 'solar') { $containers[4] } else { $containers[3] }
    $result = Invoke-Wsl "$prefix docker exec -i $container python - $industry" 15 $briefingProbe
    if ($result.code -eq 0) {
        $state = $result.text | ConvertFrom-Json
        Write-Output ("BRE_READINESS industry={0} date={1} stage={2} web={3} teams_configured={4} delivery={5} claimed={6}" -f
            $industry, $state.issue_date, $state.stage, $state.web_verified, $state.teams_configured,
            $state.delivery_status, $state.delivery_claimed_at)
    } else {
        Write-Output "BRE_READINESS_UNAVAILABLE industry=$industry"
    }
}
$n8n = $containers[2]
$active = Invoke-Wsl "$prefix docker exec $n8n n8n list:workflow --active=true" 35
if ($active.code -eq 0) {
    foreach ($industry in @('solar', 'wind')) {
        $expected = "BRE-$($industry.ToUpperInvariant())-04-Deliver"
        Write-Output "BRE_N8N_DELIVERY_ACTIVE industry=$industry enabled=$($active.text.Contains($expected))"
    }
    $mediaPattern = '\uBBF8\uAD6D\s*(\uC5B8\uB860|\uB274\uC2A4)|\b(?:U\.?S\.?|American)\s+(?:News|Media|Press)\b'
    $matchesCount = @($active.text -split "`n" | Where-Object { $_ -match $mediaPattern }).Count
    Write-Output "BRE_N8N_US_MEDIA_ACTIVE_NAME_MATCHES=$matchesCount"
} else { Write-Output 'BRE_N8N_ACTIVE_WORKFLOW_LIST_UNAVAILABLE' }

$solarContainer = $containers[4]
if ($status.text -notmatch "(?m)^/${solarContainer} running healthy\s*$") {
    throw 'SOLAR_CONTAINER_NOT_READY'
}
$recoverySource = Get-Content -LiteralPath (Join-Path $PSScriptRoot '..\solar_news\recover_issue_20261130.py') -Raw
Write-Output 'SOLAR_RECOVERY_MODE=WEB_PUBLICATION'
$result = Invoke-Wsl "$prefix docker exec -i $solarContainer python -u -" 210 $recoverySource
if ($result.text) { Write-Output $result.text }
if ($result.code -ne 0) { throw "SOLAR_WEB_RECOVERY_FAILED exit=$($result.code) reason=$($result.reason)" }
