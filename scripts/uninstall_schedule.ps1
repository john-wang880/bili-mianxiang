param([string]$TaskName = "BiliMianxiangDaily")
Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
Write-Host "已删除计划任务 [$TaskName]"
