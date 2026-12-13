# 下载 B站投稿命令行工具 biliup-rs（开源：https://github.com/biliup/biliup-rs）到 tools\biliup\
# GitHub 访问慢的话，也可以手动去上面的 Releases 页面下载 Windows 版 zip，解压出 biliup.exe 放到 tools\biliup\
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$dest = Join-Path $root "tools\biliup"
New-Item -ItemType Directory -Force $dest | Out-Null

$rel = Invoke-RestMethod "https://api.github.com/repos/biliup/biliup-rs/releases/latest" -Headers @{ "User-Agent" = "bili-mianxiang-setup" }
$asset = $rel.assets | Where-Object { $_.name -match "windows" -and $_.name -match "\.zip$" } | Select-Object -First 1
if (-not $asset) { throw "没找到 Windows 版安装包，请手动下载：https://github.com/biliup/biliup-rs/releases" }

Write-Host "下载 $($asset.name)（$([math]::Round($asset.size / 1MB, 1)) MB）..."
$tmp = Join-Path $env:TEMP ("biliup_" + [guid]::NewGuid().ToString("N"))
New-Item -ItemType Directory -Force $tmp | Out-Null
$zip = Join-Path $tmp $asset.name
Invoke-WebRequest $asset.browser_download_url -OutFile $zip
Expand-Archive $zip -DestinationPath (Join-Path $tmp "x") -Force
$exe = Get-ChildItem (Join-Path $tmp "x") -Recurse -Filter "biliup.exe" | Select-Object -First 1
if (-not $exe) { throw "压缩包里没找到 biliup.exe" }
Copy-Item $exe.FullName (Join-Path $dest "biliup.exe") -Force
Remove-Item $tmp -Recurse -Force
Write-Host "完成：$dest\biliup.exe（版本 $($rel.tag_name)）"
Write-Host "下一步：运行 scripts\login_bilibili.ps1 扫码登录 B站"
