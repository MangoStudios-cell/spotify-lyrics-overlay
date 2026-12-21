# Packages Spotify Lyrics Overlay into dist\spotify-lyrics-overlay.zip.
#
#   powershell -NoProfile -ExecutionPolicy Bypass -File .\package.ps1
#       Builds the zip + dist\install-online.ps1 and prints its SHA-256 plus
#       the local and shareable one-line installer commands.
#
#   powershell -NoProfile -ExecutionPolicy Bypass -File .\package.ps1 -Url "https://example.com/spotify-lyrics-overlay.zip"
#       Uses a different direct download URL for the online installer script.
#
# The zip contains only the files needed to install and run the app
# (no .venv, no logs, no README/LICENSE/test helpers, no saved settings).
# Publish the zip and dist\install-online.ps1 together in one GitHub release
# (the defaults assume the release asset URLs under
# MangoStudios-cell/spotify-lyrics-overlay). README.md is intentionally NOT in
# the zip so its one-line install command can mention the zip's SHA-256.

param(
    [string]$OutDir = (Join-Path $PSScriptRoot "dist"),
    [string]$Url = "https://github.com/MangoStudios-cell/spotify-lyrics-overlay/releases/latest/download/spotify-lyrics-overlay.zip"
)

$ErrorActionPreference = "Stop"
$root = $PSScriptRoot
if (-not $root) { $root = (Get-Location).Path }

# Files shipped in the zip, relative to the project folder.
$files = @(
    "main.py",
    "overlay.py",
    "spotify.py",
    "lyrics.py",
    "hotkeys.py",
    "settings.py",
    "requirements.txt",
    "assets\meadow.png",
    "app.ico",
    "launch.vbs",
    "install.ps1",
    "uninstall.ps1",
    "package.ps1",
    "build-exe.ps1",
    "make_meadow.py",
    "make_icon.py",
    "START-HERE.bat",
    "run-debug.bat",
    "diagnose.py",
    "diagnose.bat",
    "LICENSE"
)

# Generate the bundled picture/icon if they are missing.
$venvPy = Join-Path $root ".venv\Scripts\python.exe"
if ((Test-Path -LiteralPath $venvPy)) {
    if (-not (Test-Path -LiteralPath (Join-Path $root "assets\meadow.png")) -and (Test-Path -LiteralPath (Join-Path $root "make_meadow.py"))) {
        & $venvPy (Join-Path $root "make_meadow.py") | Out-Null
    }
    if (-not (Test-Path -LiteralPath (Join-Path $root "app.ico")) -and (Test-Path -LiteralPath (Join-Path $root "make_icon.py"))) {
        & $venvPy (Join-Path $root "make_icon.py") | Out-Null
    }
}

foreach ($rel in $files) {
    $full = Join-Path $root $rel
    if (-not (Test-Path -LiteralPath $full)) {
        throw "Missing file needed for the package: $rel"
    }
}

$stage = Join-Path $env:TEMP ("slo_pack_" + [guid]::NewGuid().ToString("N"))
$appDir = Join-Path $stage "spotify-lyrics-overlay"
New-Item -ItemType Directory -Path $appDir -Force | Out-Null
try {
    foreach ($rel in $files) {
        $src = Join-Path $root $rel
        $dst = Join-Path $appDir $rel
        $dstDir = Split-Path -Parent $dst
        if (-not (Test-Path -LiteralPath $dstDir)) { New-Item -ItemType Directory -Path $dstDir -Force | Out-Null }
        Copy-Item -LiteralPath $src -Destination $dst -Force
    }

    if (-not (Test-Path -LiteralPath $OutDir)) { New-Item -ItemType Directory -Path $OutDir -Force | Out-Null }
    $zip = Join-Path $OutDir "spotify-lyrics-overlay.zip"
    if (Test-Path -LiteralPath $zip) { Remove-Item -LiteralPath $zip -Force }
    Compress-Archive -Path $appDir -DestinationPath $zip -CompressionLevel Optimal
} finally {
    Remove-Item -LiteralPath $stage -Recurse -Force -ErrorAction SilentlyContinue
}

$info = Get-Item -LiteralPath $zip
$hash = (Get-FileHash -LiteralPath $zip -Algorithm SHA256).Hash.ToLowerInvariant()
$sizeKb = [math]::Round($info.Length / 1KB, 1)

$onlineScript = Join-Path $OutDir "install-online.ps1"
$onlineTemplate = @'
$ErrorActionPreference = 'Stop'
Write-Host 'Downloading Spotify Lyrics Overlay...'
$z = Join-Path $env:TEMP 'slo_download.zip'
$d = Join-Path $env:TEMP 'slo_download'
Invoke-WebRequest -Uri '<ZIP-URL>' -OutFile $z -UseBasicParsing
$actual = (Get-FileHash -LiteralPath $z -Algorithm SHA256).Hash.ToLowerInvariant()
if ($actual -ne '<SHA256>') { Remove-Item -LiteralPath $z -Force -ErrorAction SilentlyContinue; throw 'Checksum mismatch: the download was corrupted or the zip at the URL changed.' }
Remove-Item -LiteralPath $d -Recurse -Force -ErrorAction SilentlyContinue
Expand-Archive -LiteralPath $z -DestinationPath $d -Force
$installer = (Get-ChildItem -LiteralPath $d -Recurse -Filter install.ps1 | Select-Object -First 1).FullName
if (-not $installer) { throw 'The zip did not contain install.ps1.' }
# Install into a stable per-user folder (not %TEMP%) so shortcuts and the
# Start-with-Windows entry keep working after temp cleanup and updates.
$dest = Join-Path $env:LOCALAPPDATA 'Programs\SpotifyLyricsOverlay'
New-Item -ItemType Directory -Path $dest -Force | Out-Null
Get-CimInstance Win32_Process -Filter "Name='pythonw.exe'" | Where-Object { $_.CommandLine -and $_.CommandLine -like "*$dest*" } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
Start-Sleep -Milliseconds 500
Copy-Item -Path (Join-Path (Split-Path -Parent $installer) '*') -Destination $dest -Recurse -Force
Remove-Item -LiteralPath $z -Force -ErrorAction SilentlyContinue
Remove-Item -LiteralPath $d -Recurse -Force -ErrorAction SilentlyContinue
# Run the installer in its own PowerShell with -ExecutionPolicy Bypass, so it
# still works when this script was pasted into a Restricted session (e.g.
# "irm ... | iex" typed straight into a normal Windows PowerShell prompt).
& powershell.exe -NoProfile -ExecutionPolicy Bypass -File (Join-Path $dest 'install.ps1')
exit $LASTEXITCODE
'@
$onlineBody = $onlineTemplate.Replace('<ZIP-URL>', $Url).Replace('<SHA256>', $hash)
# Write UTF-8 WITHOUT a BOM: a BOM read by Invoke-RestMethod and piped into
# Invoke-Expression turns the first "$ErrorActionPreference" into garbage.
[System.IO.File]::WriteAllText($onlineScript, $onlineBody, (New-Object System.Text.UTF8Encoding($false)))

$onlineUrl = ($Url -replace '/[^/]+$', '/install-online.ps1')
$oneLiner = 'powershell -NoProfile -ExecutionPolicy Bypass -Command "irm ''' + $onlineUrl + ''' | iex"'
# -EncodedCommand is the primary shareable line: it works the same in
# PowerShell, Windows Terminal and cmd.exe, needs no quoting, and is not
# tripped up by terminals/policies that block "irm ... | iex".
$encodedCommand = 'powershell -NoProfile -ExecutionPolicy Bypass -EncodedCommand ' + [Convert]::ToBase64String([Text.Encoding]::Unicode.GetBytes($onlineBody))

Write-Host ""
Write-Host "Packaged: $zip" -ForegroundColor Green
Write-Host "Size:     $sizeKb KB"
Write-Host "SHA-256:  $hash"
Write-Host "Online installer script: $onlineScript"
Write-Host ""
Write-Host "Local one-liner (works right now on this PC; paste into PowerShell, Windows Terminal or cmd):"
Write-Host ""
Write-Host ('  powershell -NoProfile -ExecutionPolicy Bypass -File "' + $root + '\install.ps1"')
Write-Host ""
Write-Host "One-line install command to share with friends (paste into PowerShell, Windows Terminal or cmd):"
Write-Host ""
Write-Host ("  " + $encodedCommand)
Write-Host ""
Write-Host "Short alternative (same thing via a readable URL; works where remote scripts are allowed):"
Write-Host ""
Write-Host ("  " + $oneLiner)
Write-Host ""
Write-Host "Publish both files in the same GitHub release:"
Write-Host "  gh release create vX.Y.Z `"$zip`" `"$onlineScript`" --repo <owner>/<repo>"
Write-Host ""
exit 0
