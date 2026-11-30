$ErrorActionPreference = 'Stop'
if ($env:COMPUTERNAME -ne 'DESKTOP-EVU6USL' -or $env:NEWS_REPORT_MODE -ne 'diagnose') {
    throw 'Unexpected server or operation'
}
Get-Volume | Where-Object DriveLetter | ForEach-Object {
    Write-Output ("HOST_VOLUME letter={0} type={1} health={2} free_bytes={3} size_gib={4:N1}" -f
        $_.DriveLetter, $_.DriveType, $_.HealthStatus, $_.SizeRemaining, ($_.Size / 1GB))
}
$targets = [ordered]@{
    user_temp = $env:TEMP
    windows_temp = (Join-Path $env:SystemRoot 'Temp')
    windows_update_download = (Join-Path $env:SystemRoot 'SoftwareDistribution\Download')
    windows_delivery_cache = (Join-Path $env:ProgramData 'Microsoft\Windows\DeliveryOptimization\Cache')
    user_crash_dumps = (Join-Path $env:LOCALAPPDATA 'CrashDumps')
    windows_minidumps = (Join-Path $env:SystemRoot 'Minidump')
    windows_error_archive = (Join-Path $env:ProgramData 'Microsoft\Windows\WER\ReportArchive')
    pip_cache = (Join-Path $env:LOCALAPPDATA 'pip\Cache')
    npm_cache = (Join-Path $env:LOCALAPPDATA 'npm-cache\_cacache')
    uv_cache = (Join-Path $env:LOCALAPPDATA 'uv\cache')
    playwright_cache = (Join-Path $env:LOCALAPPDATA 'ms-playwright')
    edge_browser_cache = (Join-Path $env:LOCALAPPDATA 'Microsoft\Edge\User Data\Default\Cache')
    chrome_browser_cache = (Join-Path $env:LOCALAPPDATA 'Google\Chrome\User Data\Default\Cache')
    windows_memory_dump = (Join-Path $env:SystemRoot 'MEMORY.DMP')
    wsl_swap = (Join-Path $env:TEMP 'swap.vhdx')
}
$old = [DateTime]::UtcNow.AddDays(-14)
foreach ($label in $targets.Keys) {
    $path = $targets[$label]
    if (!$path -or !(Test-Path -LiteralPath $path)) { continue }
    $info = Get-Item -LiteralPath $path -Force
    if ($info.Attributes -band [IO.FileAttributes]::ReparsePoint) { continue }
    $files = if ($info.PSIsContainer) {
        @(Get-ChildItem -LiteralPath $path -File -Recurse -Force -ErrorAction SilentlyContinue |
            Where-Object { -not ($_.Attributes -band [IO.FileAttributes]::ReparsePoint) })
    } else { @($info) }
    $sum = ($files | Measure-Object -Property Length -Sum).Sum
    $older = ($files | Where-Object LastWriteTimeUtc -lt $old | Measure-Object -Property Length -Sum).Sum
    Write-Output ("HOST_STORAGE_USAGE {0} files={1} mib={2:N1} older_than_14_days_mib={3:N1}" -f
        $label, $files.Count, ($sum / 1MB), ($older / 1MB))
}
$registrations = @(Get-ChildItem 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Lxss' |
    Get-ItemProperty | Where-Object DistributionName -eq 'Ubuntu-24.04')
if ($registrations.Count -eq 1) {
    $base = $registrations[0].BasePath -replace '^\\\\\?\\', ''
    $disk = Get-Item -LiteralPath (Join-Path $base 'ext4.vhdx') -Force -ErrorAction SilentlyContinue
    if ($disk) { Write-Output ("WSL_VHD_SIZE_GIB={0:N1}" -f ($disk.Length / 1GB)) }
}
