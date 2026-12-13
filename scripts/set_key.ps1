# 把 OpenAI API Key 写进 .env。
# 用法：先复制你的 Key（Ctrl+C），再运行：
#   powershell -ExecutionPolicy Bypass -File D:\bili-mianxiang\scripts\set_key.ps1
# 用中转的话加上地址：... set_key.ps1 -BaseUrl https://api.xxx.com/v1
param([string]$BaseUrl = "")

$root = Split-Path -Parent $PSScriptRoot
$envFile = Join-Path $root ".env"
$pattern = '^sk-[A-Za-z0-9_\-]{20,}$'

$key = ""
try { $key = ("" + (Get-Clipboard -Raw)).Trim() } catch {}
if ($key -notmatch $pattern) {
    Write-Host "剪贴板里没找到 Key。"
    $key = ("" + (Read-Host "请在这里粘贴 Key（Ctrl+V 或单击右键）然后回车")).Trim()
}
if ($key -notmatch $pattern) {
    Write-Host "这看起来不像 OpenAI 的 Key（应该以 sk- 开头、中间没有空格），没有写入。"
    exit 1
}

function Set-EnvLine([System.Collections.Generic.List[string]]$lines, [string]$name, [string]$value) {
    for ($i = 0; $i -lt $lines.Count; $i++) {
        if ($lines[$i] -match "^\s*$name\s*=") { $lines[$i] = "$name=$value"; return }
    }
    $lines.Add("$name=$value")
}

$lines = New-Object System.Collections.Generic.List[string]
if (Test-Path $envFile) { foreach ($l in [IO.File]::ReadAllLines($envFile)) { $lines.Add($l) } }
Set-EnvLine $lines "OPENAI_API_KEY" $key
if ($BaseUrl) { Set-EnvLine $lines "OPENAI_BASE_URL" $BaseUrl.Trim() }
[IO.File]::WriteAllLines($envFile, $lines, (New-Object System.Text.UTF8Encoding $false))

$masked = $key.Substring(0, 8) + "..." + $key.Substring($key.Length - 4)
Write-Host "已写入 $envFile"
Write-Host "  OPENAI_API_KEY=$masked"
if ($BaseUrl) { Write-Host "  OPENAI_BASE_URL=$BaseUrl" }
