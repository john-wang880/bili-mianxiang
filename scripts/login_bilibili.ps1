# 登录 B站：在弹出的菜单里选「扫码登录」，用 B站 App 扫终端里的二维码。
# 登录信息保存在 secrets\cookies.json（相当于你的登录凭证，不要发给别人）。
$root = Split-Path -Parent $PSScriptRoot
$exe = Join-Path $root "tools\biliup\biliup.exe"
$cookie = Join-Path $root "secrets\cookies.json"
if (-not (Test-Path $exe)) { Write-Host "先运行 scripts\get_biliup.ps1 下载 biliup"; exit 1 }
New-Item -ItemType Directory -Force (Split-Path $cookie) | Out-Null
& $exe -u $cookie login
if (Test-Path $cookie) { Write-Host "登录成功，凭证已保存到 $cookie" }
