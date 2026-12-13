# 在桌面创建「一日一面相」快捷方式，双击即可打开工作台
$root = Split-Path -Parent $PSScriptRoot
$desktop = [Environment]::GetFolderPath("Desktop")
$lnk = Join-Path $desktop "一日一面相.lnk"
$shell = New-Object -ComObject WScript.Shell
$s = $shell.CreateShortcut($lnk)
$s.TargetPath = Join-Path $root "start_app.bat"
$s.WorkingDirectory = $root
$s.IconLocation = "$env:SystemRoot\System32\imageres.dll,108"
$s.Description = "一日一面相 · 输入人物，自动生成并投稿 B站视频"
$s.Save()
Write-Host "已创建桌面快捷方式：$lnk"
