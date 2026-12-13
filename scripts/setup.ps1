# 一键安装：创建虚拟环境、安装依赖、生成 .env
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

if (-not (Test-Path ".venv\Scripts\python.exe")) {
    Write-Host "创建虚拟环境 .venv ..."
    if (Get-Command py -ErrorAction SilentlyContinue) { py -3 -m venv .venv } else { python -m venv .venv }
}
Write-Host "安装依赖（如果很慢，可加清华源：-i https://pypi.tuna.tsinghua.edu.cn/simple）..."
& .\.venv\Scripts\python.exe -m pip install -U pip
& .\.venv\Scripts\python.exe -m pip install -r requirements.txt

if (-not (Test-Path ".env")) {
    Copy-Item ".env.example" ".env"
    Write-Host "已生成 .env，请用记事本打开填写 OPENAI_API_KEY（和中转地址 OPENAI_BASE_URL）"
}
foreach ($d in "output", "logs", "tools", "secrets", "assets\bgm") { New-Item -ItemType Directory -Force $d | Out-Null }

Write-Host ""
Write-Host "安装完成。下一步："
Write-Host "  1. 编辑 .env 填 API Key"
Write-Host "  2. .\.venv\Scripts\python.exe main.py check"
Write-Host "  3. .\.venv\Scripts\python.exe main.py make-character   # 生成看板娘"
Write-Host "  4. .\.venv\Scripts\python.exe main.py run --no-upload  # 先生成一期看看效果"
