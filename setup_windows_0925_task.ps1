param(
    [switch]$Uninstall
)

$ErrorActionPreference = 'Stop'
$RepoDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$PyCmd = (Get-Command python -ErrorAction SilentlyContinue | Select-Object -First 1).Source
if (-not $PyCmd) {
    $PyCmd = 'python'
}

$Task925 = 'DWatchList_Local_0925'
$Task932 = 'DWatchList_Local_0932'

if ($Uninstall) {
    foreach ($t in @($Task925, $Task932)) {
        schtasks.exe /Delete /TN $t /F 2>$null | Out-Null
        Write-Host "已移除计划任务: $t"
    }
    exit 0
}

$Cmd925 = "cmd /c cd /d `"$RepoDir`" && `"$PyCmd`" local_auction_0925.py --mode 0925 --open-report"
$Cmd932 = "cmd /c cd /d `"$RepoDir`" && `"$PyCmd`" local_auction_0925.py --mode 0932 --no-pull --open-report"

schtasks.exe /Create /TN $Task925 /TR $Cmd925 /SC WEEKLY /D MON,TUE,WED,THU,FRI /ST 09:25 /F | Out-Null
if ($LASTEXITCODE -ne 0) { throw "创建任务 $Task925 失败" }

schtasks.exe /Create /TN $Task932 /TR $Cmd932 /SC WEEKLY /D MON,TUE,WED,THU,FRI /ST 09:32 /F | Out-Null
if ($LASTEXITCODE -ne 0) { throw "创建任务 $Task932 失败" }

Write-Host "✅ 已创建 Windows 工作日定时任务："
Write-Host "   1) $Task925 -> 每个交易日 09:25:00 自动拉取并弹出竞价秒报"
Write-Host "   2) $Task932 -> 每个交易日 09:32:00 自动执行 V50.0 放量破均出货锁复核"
Write-Host "如需卸载，请运行：powershell -ExecutionPolicy Bypass -File setup_windows_0925_task.ps1 -Uninstall"
