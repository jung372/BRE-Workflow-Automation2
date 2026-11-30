$ErrorActionPreference = 'Stop'
if ($env:COMPUTERNAME -ne 'DESKTOP-EVU6USL' -or $env:NEWS_REPORT_MODE -ne 'diagnose') {
    throw 'Unexpected server or operation'
}

function Invoke-Wsl([string]$Arguments, [int]$Timeout = 25) {
    $info = [System.Diagnostics.ProcessStartInfo]::new()
    $info.FileName = 'wsl.exe'
    $info.Arguments = $Arguments
    $info.UseShellExecute = $false
    $info.CreateNoWindow = $true
    $info.RedirectStandardOutput = $true
    $info.RedirectStandardError = $true
    $process = [System.Diagnostics.Process]::Start($info)
    try {
        $stdout = $process.StandardOutput.ReadToEndAsync()
        $stderr = $process.StandardError.ReadToEndAsync()
        if (!$process.WaitForExit($Timeout * 1000)) {
            $process.Kill()
            return @{ code = -1; text = ''; ioError = $false }
        }
        $output = $stdout.GetAwaiter().GetResult() -replace '\x00', ''
        $errorText = $stderr.GetAwaiter().GetResult() -replace '\x00', ''
        return @{ code = $process.ExitCode; text = $output.Trim(); ioError = (
            $errorText -match 'I/O error|Input/output error|(?:getpwnam|getpwuid)\([^)]*\) failed 5'
        ) }
    } finally { $process.Dispose() }
}

$distro = 'Ubuntu-24.04'
$prefix = "-d $distro --exec"
$probe = Invoke-Wsl "$prefix /usr/bin/id -u"
Write-Output "WSL_INITIAL_CODE=$($probe.code) IO_ERROR=$($probe.ioError)"
if ($probe.code -ne 0) {
    if (!$probe.ioError) { throw 'WSL_FAILURE_REQUIRES_SEPARATE_DIAGNOSIS' }
    $registrations = @(Get-ChildItem 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Lxss' |
        Get-ItemProperty | Where-Object DistributionName -eq $distro)
    if ($registrations.Count -ne 1 -or $registrations[0].BasePath -notmatch '([A-Za-z]):\\') {
        throw 'WSL_HOST_VOLUME_NOT_IDENTIFIED'
    }
    $volume = Get-Volume -DriveLetter $Matches[1]
    Write-Output ("WSL_HOST_VOLUME letter={0} health={1} free_gib={2:N1}" -f
        $volume.DriveLetter, $volume.HealthStatus, ($volume.SizeRemaining / 1GB))
    $null = Get-WinEvent -ListLog System
    $events = @(Get-WinEvent -FilterHashtable @{
        LogName = 'System'
        StartTime = (Get-Date).AddHours(-6)
        Id = @(7, 11, 15, 51, 55, 57, 98, 129, 140, 153, 154, 157)
    } -ErrorAction SilentlyContinue | Where-Object {
        $_.ProviderName -match '^(disk|Ntfs|Microsoft-Windows-Ntfs|storahci|stornvme|StorPort|Microsoft-Windows-StorPort|volmgr)$'
    })
    foreach ($event in $events) {
        Write-Output ("HOST_STORAGE_EVENT id={0} provider={1} at={2:o}" -f
            $event.Id, $event.ProviderName, $event.TimeCreated.ToUniversalTime())
    }
    if ($volume.HealthStatus -ne 'Healthy' -or $volume.SizeRemaining -lt 1GB -or $events.Count) {
        throw 'HOST_STORAGE_CHECK_BLOCKED_DISTRO_RESTART'
    }
    $stop = Invoke-Wsl "--terminate $distro"
    Write-Output "WSL_TERMINATE_CODE=$($stop.code)"
    if ($stop.code -ne 0) { throw 'WSL_DISTRO_TERMINATION_FAILED' }
    $probe = Invoke-Wsl "$prefix /usr/bin/id -u" 40
    Write-Output "WSL_RESTART_PROBE_CODE=$($probe.code) IO_ERROR=$($probe.ioError)"
    if ($probe.code -ne 0) { throw 'WSL_DISTRO_STILL_UNAVAILABLE' }
}

$supervisor = Get-ScheduledTask -TaskName 'Personal n8n Supervisor'
if ($supervisor.State -ne 'Running') {
    Start-ScheduledTask -TaskName $supervisor.TaskName
}

$containers = @('n8n-personal-postgres-1', 'n8n-personal-n8n-runner-1', 'n8n-personal-n8n-1',
    'bre-wind-news-news-service-1', 'bre-solar-news-solar-news-service-1')
for ($attempt = 0; $attempt -lt 8; $attempt++) {
    $status = Invoke-Wsl "$prefix docker inspect --format `"{{.Name}} {{.State.Status}} {{if .State.Health}}{{.State.Health.Status}}{{end}}`" $($containers -join ' ')" 12
    if ($status.code -eq 0 -and $status.text -notmatch '(?m) (exited|created|restarting|dead|unhealthy|starting)\b') { break }
    Start-Sleep -Seconds 4
}
if ($status.code -ne 0) { throw 'WSL_DOCKER_STATUS_UNAVAILABLE' }
Write-Output $status.text
if ($status.text -match '(?m) (exited|created|restarting|dead|unhealthy|starting)\b') {
    throw 'WSL_DOCKER_SERVICES_NOT_READY'
}
