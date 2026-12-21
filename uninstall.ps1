# Spotify Lyrics Overlay - terminal uninstaller.
#
#   powershell -NoProfile -ExecutionPolicy Bypass -File .\uninstall.ps1
#       Quits the running overlay, removes the Desktop shortcut and the
#       Start-with-Windows entry. Project files and settings stay.
#
#   powershell -NoProfile -ExecutionPolicy Bypass -File .\uninstall.ps1 -Purge
#       Also deletes this project folder, .venv and
#       %LOCALAPPDATA%\SpotifyLyricsOverlay (settings, cache, pictures).

param(
    [switch]$Purge
)

$ErrorActionPreference = "Continue"

$root = $PSScriptRoot
if (-not $root) { $root = (Get-Location).Path }
$rootLower = $root.ToLowerInvariant().TrimEnd("\")

Write-Host ""
Write-Host "  Spotify Lyrics Overlay - uninstaller" -ForegroundColor White
Write-Host "  Folder: $root"

# --- 1. Stop the running overlay --------------------------------------
$stopped = 0
$procs = Get-CimInstance Win32_Process -Filter "Name='python.exe' OR Name='pythonw.exe'" -ErrorAction SilentlyContinue
foreach ($p in $procs) {
    $cmdLine = "" + $p.CommandLine
    $lower = $cmdLine.ToLowerInvariant()
    if ($lower.Contains($rootLower) -and ($lower.Contains("main.py") -or $lower.Contains("spotifylyricsoverlay"))) {
        try {
            Stop-Process -Id $p.ProcessId -Force -ErrorAction Stop
            $stopped++
        } catch {
            # already gone
        }
    }
}
foreach ($exeName in @("SpotifyLyricsOverlay", "Spotify Lyrics Overlay")) {
    Get-Process -Name $exeName -ErrorAction SilentlyContinue | ForEach-Object {
        try {
            Stop-Process -Id $_.Id -Force -ErrorAction Stop
            $stopped++
        } catch {
            # already gone
        }
    }
}
if ($stopped -gt 0) {
    Write-Host "    [ok] stopped $stopped running process(es)"
} else {
    Write-Host "    [--] no running overlay found"
}

# --- 2. Shortcuts -----------------------------------------------------
$removedAny = $false
$desktopLnk = Join-Path ([Environment]::GetFolderPath("Desktop")) "Spotify Lyrics Overlay.lnk"
$startupVbs = Join-Path ([Environment]::GetFolderPath("Startup")) "SpotifyLyricsOverlay.vbs"
foreach ($file in @($desktopLnk, $startupVbs)) {
    if (Test-Path -LiteralPath $file) {
        Remove-Item -LiteralPath $file -Force -ErrorAction SilentlyContinue
        if (-not (Test-Path -LiteralPath $file)) {
            Write-Host "    [ok] removed $file"
            $removedAny = $true
        } else {
            Write-Host "    [warn] could not remove $file" -ForegroundColor Yellow
        }
    }
}
if (-not $removedAny) {
    Write-Host "    [--] no shortcuts to remove"
}

# --- 3. Optional deep clean ------------------------------------------
if ($Purge) {
    $dataDir = Join-Path $env:LOCALAPPDATA "SpotifyLyricsOverlay"
    if (Test-Path -LiteralPath $dataDir) {
        Remove-Item -LiteralPath $dataDir -Recurse -Force -ErrorAction SilentlyContinue
        if (-not (Test-Path -LiteralPath $dataDir)) { Write-Host "    [ok] removed $dataDir" }
    }
    $venv = Join-Path $root ".venv"
    if (Test-Path -LiteralPath $venv) {
        Remove-Item -LiteralPath $venv -Recurse -Force -ErrorAction SilentlyContinue
        if (-not (Test-Path -LiteralPath $venv)) { Write-Host "    [ok] removed .venv" }
    }
    if ((Test-Path -LiteralPath (Join-Path $root "main.py")) -and (Test-Path -LiteralPath (Join-Path $root "install.ps1"))) {
        # Delete the project folder itself after this script has exited.
        $safeRoot = $root.Replace('"', '')
        Start-Process -FilePath "cmd.exe" -WindowStyle Hidden -ArgumentList "/c ping -n 3 127.0.0.1 >nul & rmdir /s /q `"$safeRoot`""
        Write-Host "    [ok] project folder will be deleted in a moment: $root"
    }
    Write-Host ""
    Write-Host "Deep clean done." -ForegroundColor Green
} else {
    Write-Host ""
    Write-Host "Uninstall done. Project files and settings were kept." -ForegroundColor Green
    Write-Host "  * Reinstall any time: run install.ps1 or launch.vbs"
    Write-Host "  * Delete everything:   run uninstall.ps1 -Purge"
}
exit 0
