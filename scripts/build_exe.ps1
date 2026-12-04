<#
.SYNOPSIS
  Auto-Mint Windows 打包脚本（遵循 D:\Apps\auto-mint\{app,data,release} 规范）
.DESCRIPTION
  - 中间构建目录一律放在 %TEMP%\auto-mint-build，不污染仓库与 Documents
  - app\     放置 --onedir 秒开运行版 AutoMint.exe + _internal\
  - data\    放置持久化用户数据（首次从仓库 db.sqlite3 拷贝，重打包绝不覆盖）
  - release\ 放置外发单文件版 auto-mint-win-x64-standalone.exe
#>
param(
    [switch]$SkipFrontendBuild
)

$ErrorActionPreference = 'Stop'

$RepoRoot = Split-Path -Parent $PSScriptRoot
$Python = Join-Path $RepoRoot 'venv\Scripts\python.exe'
$AppRoot = 'D:\Apps\auto-mint'
$AppDir = Join-Path $AppRoot 'app'
$DataDir = Join-Path $AppRoot 'data'
$ReleaseDir = Join-Path $AppRoot 'release'

$TempBuildRoot = Join-Path $env:TEMP 'auto-mint-build'
$WorkDir = Join-Path $TempBuildRoot 'work'
$DistDir = Join-Path $TempBuildRoot 'dist'
$SpecDir = Join-Path $TempBuildRoot 'spec'

if (-not (Test-Path $Python)) {
    throw "未找到虚拟环境 Python: $Python"
}

if (-not $SkipFrontendBuild) {
    Write-Host '[1/5] 构建最新 Vue 前端 (frontend/dist)...' -ForegroundColor Cyan
    Push-Location (Join-Path $RepoRoot 'frontend')
    try {
        npm run build
        if ($LASTEXITCODE -ne 0) { throw 'npm run build 失败' }
    } finally {
        Pop-Location
    }
}

Write-Host '[2/5] 检查 PyInstaller...' -ForegroundColor Cyan
& $Python -m PyInstaller --version 2>$null
if ($LASTEXITCODE -ne 0) {
    throw 'venv 中未安装 pyinstaller，请先执行: venv\Scripts\python.exe -m pip install pyinstaller'
}

Write-Host '[3/5] 准备临时构建目录 (%TEMP%\auto-mint-build)...' -ForegroundColor Cyan
if (Test-Path $TempBuildRoot) {
    Remove-Item -Recurse -Force $TempBuildRoot
}
New-Item -ItemType Directory -Force -Path $WorkDir, $DistDir, $SpecDir | Out-Null
New-Item -ItemType Directory -Force -Path $AppDir, $DataDir, (Join-Path $DataDir 'logs'), $ReleaseDir | Out-Null

$CommonArgs = @(
    '--noconfirm',
    '--clean',
    '--windowed',
    '--paths', $RepoRoot,
    '--workpath', $WorkDir,
    '--distpath', $DistDir,
    '--specpath', $SpecDir,
    '--add-data', "$RepoRoot\frontend\dist;frontend\dist"
)

foreach ($app in @('account', 'backend', 'backtest', 'data', 'strategy', 'trading')) {
    $CommonArgs += @('--collect-submodules', $app)
    $migDir = Join-Path $RepoRoot "$app\migrations"
    if (Test-Path $migDir) {
        $CommonArgs += @('--add-data', "$migDir;$app\migrations")
    }
    $mgmtDir = Join-Path $RepoRoot "$app\management"
    if (Test-Path $mgmtDir) {
        $CommonArgs += @('--add-data', "$mgmtDir;$app\management")
    }
}

foreach ($pkg in @('rest_framework', 'django_filters', 'corsheaders')) {
    $CommonArgs += @('--collect-submodules', $pkg, '--collect-data', $pkg)
}
foreach ($dataPkg in @('django.contrib.admin', 'akshare', 'mini_racer', 'certifi', 'tzdata', 'webview', 'clr_loader', 'pythonnet')) {
    $CommonArgs += @('--collect-all', $dataPkg)
}
$CommonArgs += @('--hidden-import', 'clr')

$EntryScript = Join-Path $RepoRoot 'desktop_main.py'

Write-Host '[4/5] 打包 --onedir 秒开运行版 -> D:\Apps\auto-mint\app\AutoMint.exe...' -ForegroundColor Cyan
& $Python -m PyInstaller @CommonArgs --onedir --name AutoMint $EntryScript
if ($LASTEXITCODE -ne 0) { throw 'PyInstaller --onedir 构建失败' }

if (Test-Path $AppDir) {
    Remove-Item -Recurse -Force $AppDir
}
New-Item -ItemType Directory -Force -Path $AppDir | Out-Null
Copy-Item -Recurse -Force (Join-Path $DistDir 'AutoMint\*') $AppDir

# 首次初始化持久化数据库（绝不覆盖已有的 D:\Apps\auto-mint\data\db.sqlite3）
$TargetDb = Join-Path $DataDir 'db.sqlite3'
$RepoDb = Join-Path $RepoRoot 'db.sqlite3'
if (-not (Test-Path $TargetDb)) {
    if (Test-Path $RepoDb) {
        Copy-Item -Force $RepoDb $TargetDb
        Write-Host "已首次初始化数据文件: $TargetDb" -ForegroundColor Green
    } else {
        Write-Host '仓库无 db.sqlite3，首次启动 exe 将自动创建迁移空库。' -ForegroundColor Yellow
    }
} else {
    Write-Host "保留现有持久化数据库（未覆盖）: $TargetDb" -ForegroundColor Green
}

Write-Host '[5/5] 打包 --onefile 外发版 -> D:\Apps\auto-mint\release\auto-mint-win-x64-standalone.exe...' -ForegroundColor Cyan
& $Python -m PyInstaller @CommonArgs --onefile --name auto-mint-win-x64-standalone $EntryScript
if ($LASTEXITCODE -ne 0) { throw 'PyInstaller --onefile 构建失败' }

Copy-Item -Force (Join-Path $DistDir 'auto-mint-win-x64-standalone.exe') (Join-Path $ReleaseDir 'auto-mint-win-x64-standalone.exe')

Write-Host '================================================' -ForegroundColor Green
Write-Host "打包完成！" -ForegroundColor Green
Write-Host "  秒开版 : $AppDir\AutoMint.exe"
Write-Host "  数据区 : $DataDir"
Write-Host "  外发版 : $ReleaseDir\auto-mint-win-x64-standalone.exe"
Write-Host '================================================' -ForegroundColor Green
