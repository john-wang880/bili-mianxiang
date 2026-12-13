# 安装工作流自身的每日任务。三个触发器均以北京时间解释。
param([string]$TaskName = "BiliMianxiangDaily")
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$python = Join-Path $root ".venv\Scripts\pythonw.exe"
if (!(Test-Path -LiteralPath $python -PathType Leaf)) {throw "找不到项目 Python"}
$zone = [TimeSpan]::FromHours(8)
$now = [DateTimeOffset]::UtcNow.ToOffset($zone)
$triggers = foreach ($hour in @(9,18,19)) {
    $slot = [DateTimeOffset]::new($now.Year,$now.Month,$now.Day,$hour,0,0,$zone)
    if ($slot -le $now) {$slot = $slot.AddDays(1)}
    $trigger = New-ScheduledTaskTrigger -Daily -At $slot.LocalDateTime
    $trigger.StartBoundary = $slot.UtcDateTime.ToString("yyyy-MM-dd'T'HH:mm:ss'Z'")
    $trigger
}
$action = New-ScheduledTaskAction -Execute $python -Argument "-m facecast.daily" -WorkingDirectory $root
$settings = New-ScheduledTaskSettingsSet -WakeToRun -StartWhenAvailable -MultipleInstances IgnoreNew -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit (New-TimeSpan -Hours 3) -RestartCount 2 -RestartInterval (New-TimeSpan -Minutes 10)
Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $triggers -Settings $settings -Description "北京时间 09:00 自动选题和制作，18:00 检查备片，19:00 投稿。" -Force | Out-Null
$saved = Get-ScheduledTask -TaskName $TaskName
$actual = @($saved.Triggers | ForEach-Object {([DateTimeOffset]::Parse($_.StartBoundary)).ToOffset($zone).ToString("HH:mm")}) | Sort-Object
if (($actual -join ",") -ne "09:00,18:00,19:00" -or $saved.Actions.Arguments -ne "-m facecast.daily" -or $saved.State -notin @("Ready","Running")) {throw "日更任务注册未通过校验"}
Write-Output "$TaskName 已启用，北京时间 09:00 备片、18:00 检查、19:00 投稿。"
