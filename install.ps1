<#
  BR VideoHub - 一次性安装。可以重复运行：已完成的步骤会跳过。

  运行方式见 README.md。

  工作台依赖保存在项目目录。
  Python 3.12 由 uv 下载，系统里的 Python 只用来取得 uv（任何 >= 3.9 的版本都行）。
#>
param([switch]$SkipWeb)
$ErrorActionPreference = "Stop"
$Root = $PSScriptRoot
Set-Location $Root

function Check-Exit { if ($LASTEXITCODE -ne 0) { throw "上一步命令失败，退出码 $LASTEXITCODE" } }
function Step($text) { Write-Host "`n==> $text" -ForegroundColor Cyan }

$env:UV_CACHE_DIR = Join-Path $Root ".cache\uv"
$env:UV_PYTHON_INSTALL_DIR = Join-Path $Root ".python"
$env:UV_PYTHON_BIN_DIR = Join-Path $Root ".python\bin"
$env:PYTHONUTF8 = "1"

Step "uv"
$uv = Join-Path $Root ".tools\uv\Scripts\uv.exe"
if (-not (Test-Path $uv)) {
    $sysPython = (Get-Command python -ErrorAction SilentlyContinue).Source
    if (-not $sysPython) { $sysPython = (Get-Command py -ErrorAction SilentlyContinue).Source }
    if (-not $sysPython) { throw "找不到 Python。请先装任意 Python >= 3.9，再运行本脚本。" }
    & $sysPython -m venv (Join-Path $Root ".tools\uv"); Check-Exit
    & (Join-Path $Root ".tools\uv\Scripts\python.exe") -m pip install --quiet --disable-pip-version-check uv; Check-Exit
}
& $uv --version; Check-Exit

Step "Python 3.12 与虚拟环境"
& $uv python install 3.12; Check-Exit
$py = Join-Path $Root ".venv\Scripts\python.exe"
if (-not (Test-Path $py)) { & $uv venv (Join-Path $Root ".venv") --python 3.12 --python-preference only-managed; Check-Exit }

Step "后端依赖"
& $uv pip install --python $py -e "$Root[dev]"; Check-Exit

if (-not $SkipWeb) {
    Step "网页（npm）"
    if (-not (Get-Command npm -ErrorAction SilentlyContinue)) { throw "找不到 npm。请先安装 Node.js（winget install OpenJS.NodeJS.LTS）。" }
    Push-Location (Join-Path $Root "web")
    try {
    npm.cmd ci --no-audit --no-fund; Check-Exit
    npm.cmd run build; Check-Exit
    } finally { Pop-Location }
}

Step "检查"
& $py -I -c "import fastapi, uvicorn, psutil, pynvml, websockets, httpx; print('backend ok')"; Check-Exit
foreach ($t in "ffmpeg", "ffprobe") {
    if (-not (Get-Command $t -ErrorAction SilentlyContinue)) { Write-Warning "$t 没找到。视频属性、缩略图和拼接要用它：winget install Gyan.FFmpeg" }
}
Write-Host "`n完成。双击 start.bat 启动，然后打开 http://127.0.0.1:8787" -ForegroundColor Green
