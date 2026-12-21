# Builds dist\SpotifyLyricsOverlay\SpotifyLyricsOverlay.exe (windowed, no Python needed at runtime).
# Usage:  .\build-exe.ps1 [-OneFile] [-OutDir <path>]
param(
    [switch]$OneFile,
    [string]$OutDir = (Join-Path $PSScriptRoot "dist")
)

$ErrorActionPreference = "Stop"
Set-Location -LiteralPath $PSScriptRoot

$python = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"
if (-not (Test-Path -LiteralPath $python)) {
    throw "No .venv found. Run: python -m venv .venv; .venv\Scripts\pip install -r requirements.txt"
}

& $python -m pip install --quiet --upgrade pyinstaller
if ($LASTEXITCODE -ne 0) { throw "Could not install PyInstaller." }

$mode = if ($OneFile) { "--onefile" } else { "--onedir" }
$work = Join-Path $env:TEMP "SpotifyLyricsOverlay-build"
$excludes = @(
    "PySide6.QtQml", "PySide6.QtQuick", "PySide6.QtQuickWidgets",
    "PySide6.QtSql", "PySide6.QtTest", "PySide6.QtXml", "PySide6.QtSvg"
)
$excludeArgs = $excludes | ForEach-Object { "--exclude-module"; $_ }

$icon = Join-Path $PSScriptRoot "app.ico"
$assets = Join-Path $PSScriptRoot "assets"
$dataArgs = @()
if (Test-Path -LiteralPath $assets) {
    $dataArgs = @("--add-data", "$assets;assets")
}
# Optional voice packages are imported lazily; ship their data + native bits
# so call captions (faster-whisper) and Discord speaker names (uiautomation)
# work in the frozen exe as well.
$collectArgs = @(
    "--collect-all", "uiautomation",
    "--collect-data", "faster_whisper"
)

& $python -m PyInstaller --noconfirm --clean --windowed $mode `
    --name "SpotifyLyricsOverlay" `
    --icon $icon `
    --distpath $OutDir `
    --workpath $work `
    --specpath $work `
    @dataArgs `
    @collectArgs `
    @excludeArgs `
    main.py

if ($LASTEXITCODE -ne 0) { throw "PyInstaller build failed." }

if ($OneFile) {
    Write-Host "Built: $(Join-Path $OutDir 'SpotifyLyricsOverlay.exe')"
} else {
    Write-Host "Built: $(Join-Path $OutDir 'SpotifyLyricsOverlay\SpotifyLyricsOverlay.exe')"
}
