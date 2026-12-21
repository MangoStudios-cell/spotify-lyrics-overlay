# Spotify Lyrics Overlay - one-command installer for Windows.
#
# From a terminal inside this folder:
#   powershell -NoProfile -ExecutionPolicy Bypass -File .\install.ps1
#
# What it does:
#   1. Finds Python 3.9+ (tries winget if missing)
#   2. Creates .venv and installs the packages in requirements.txt
#   3. Generates any missing app files (assets\meadow.png, app.ico)
#   4. Creates the Desktop shortcut and the Start-with-Windows entry
#   5. Starts the overlay in the background (silent)
#
# Options:
#   -NoShortcuts   do not touch the Desktop / Startup shortcuts
#   -NoLaunch      do not start the overlay when done
#   -NoWinget      never try to install Python with winget

param(
    [switch]$NoShortcuts,
    [switch]$NoLaunch,
    [switch]$NoWinget
)

$ErrorActionPreference = "Stop"

function Write-Step([string]$text) {
    Write-Host ""
    Write-Host "==> $text" -ForegroundColor Cyan
}

function Write-Ok([string]$text) {
    Write-Host "    [ok] $text" -ForegroundColor DarkGreen
}

function Write-Note([string]$text) {
    Write-Host "    $text" -ForegroundColor DarkGray
}

# Returns an array like @("python") or @("py", "-3") or a full exe path
# array, or $null when no working Python 3.9+ is found.
function Find-BasePython {
    $candidates = New-Object System.Collections.ArrayList
    [void]$candidates.Add(@("python"))
    [void]$candidates.Add(@("py", "-3"))
    $localPy = Join-Path $env:LOCALAPPDATA "Programs\Python"
    if (Test-Path -LiteralPath $localPy) {
        Get-ChildItem -LiteralPath $localPy -Directory -Filter "Python3*" -ErrorAction SilentlyContinue |
            Sort-Object Name -Descending |
            ForEach-Object {
                $exe = Join-Path $_.FullName "python.exe"
                if (Test-Path -LiteralPath $exe) { [void]$candidates.Add(@($exe)) }
            }
    }
    foreach ($cand in $candidates) {
        $cmd = $cand[0]
        if ($cmd -eq "python") {
            $found = Get-Command python -ErrorAction SilentlyContinue
            if (-not $found) { continue }
            # The Microsoft Store alias lives in WindowsApps and does not run Python.
            if ($found.Source -like "*\WindowsApps\*") { continue }
        }
        $extra = @()
        if ($cand.Count -gt 1) { $extra = @($cand[1..($cand.Count - 1)]) }
        try {
            $out = & $cmd @extra -c "import sys; print(sys.version_info[0] * 100 + sys.version_info[1])" 2>$null
            if ($LASTEXITCODE -eq 0 -and $out) {
                $ver = 0
                if ([int]::TryParse(("" + ($out | Select-Object -First 1)).Trim(), [ref]$ver) -and $ver -ge 309) {
                    return ,$cand  # leading comma keeps it an array (path / exe + args)
                }
            }
        } catch {
            # try the next candidate
        }
    }
    return $null
}

function Invoke-Python($py, [string[]]$Arguments) {
    $cmd = $py[0]
    $extra = @()
    if ($py.Count -gt 1) { $extra = @($py[1..($py.Count - 1)]) }
    & $cmd @extra @Arguments
    return $LASTEXITCODE
}

$root = $PSScriptRoot
if (-not $root) { $root = (Get-Location).Path }
$venv = Join-Path $root ".venv"
$venvPy = Join-Path $venv "Scripts\python.exe"
$launch = Join-Path $root "launch.vbs"
$icon = Join-Path $root "app.ico"

try {
    Write-Host ""
    Write-Host "  Spotify Lyrics Overlay - installer" -ForegroundColor White
    Write-Note "Folder: $root"

    # --- sanity: is this the app folder? --------------------------------
    foreach ($required in @("main.py", "requirements.txt", "launch.vbs")) {
        if (-not (Test-Path -LiteralPath (Join-Path $root $required))) {
            throw "This folder does not look like the Spotify Lyrics Overlay app ($required is missing). Extract the zip / open the app folder and run install.ps1 from there."
        }
    }

    # --- 1. Python environment ------------------------------------------
    Write-Step "Python environment (.venv)"
    if (Test-Path -LiteralPath $venvPy) {
        Write-Ok "using existing .venv"
    } else {
        $py = Find-BasePython
        if (-not $py -and -not $NoWinget) {
            Write-Note "Python 3.9+ not found; trying winget (this can take a minute)..."
            $winget = Get-Command winget -ErrorAction SilentlyContinue
            if ($winget) {
                try {
                    & winget install --id Python.Python.3.12 -e --silent --accept-package-agreements --accept-source-agreements | Out-Null
                } catch {
                    Write-Note "winget could not install Python: $($_.Exception.Message)"
                }
            } else {
                Write-Note "winget is not available on this PC."
            }
            $py = Find-BasePython
        }
        if (-not $py) {
            throw "Python 3.9+ was not found. Install it from https://www.python.org/downloads/ (tick 'Add python.exe to PATH' and 'py launcher'), reopen the terminal and run this command again."
        }
        Write-Note "creating .venv with: $($py -join ' ')"
        $code = Invoke-Python $py @("-m", "venv", $venv)
        if ($code -ne 0 -or -not (Test-Path -LiteralPath $venvPy)) {
            throw "Could not create the Python environment (.venv). If Python was just installed, reopen the terminal and try again."
        }
        Write-Ok "created .venv"
    }

    # --- 2. Packages -----------------------------------------------------
    Write-Step "Dependencies"
    $probe = "import PySide6.QtWidgets, requests, winrt.windows.media.control"
    $code = 1
    try {
        & $venvPy -c $probe 2>$null | Out-Null
        $code = $LASTEXITCODE
    } catch {
        $code = 1
    }
    if ($code -eq 0) {
        Write-Ok "packages already installed"
    } else {
        Write-Note "Installing packages (one-time download, can take a minute)..."
        & $venvPy -m pip install --disable-pip-version-check --quiet --upgrade pip
        if ($LASTEXITCODE -ne 0) { throw "Could not update pip." }
        & $venvPy -m pip install --disable-pip-version-check --quiet -r (Join-Path $root "requirements.txt")
        if ($LASTEXITCODE -ne 0) { throw "Installing requirements.txt failed (check the internet connection and try again)." }
        & $venvPy -c $probe 2>$null | Out-Null
        if ($LASTEXITCODE -ne 0) { throw "Packages installed but the import check still fails." }
        Write-Ok "packages installed"
    }

    # --- 3. Generated app files -----------------------------------------
    Write-Step "App files"
    $meadow = Join-Path $root "assets\meadow.png"
    if (Test-Path -LiteralPath $meadow) {
        Write-Ok "bundled meadow picture present"
    } else {
        $maker = Join-Path $root "make_meadow.py"
        if (Test-Path -LiteralPath $maker) {
            & $venvPy $maker
            if ($LASTEXITCODE -ne 0 -or -not (Test-Path -LiteralPath $meadow)) { throw "Could not generate assets\meadow.png." }
            Write-Ok "generated assets\meadow.png"
        } else {
            Write-Note "[warn] assets\meadow.png is missing; the picture theme will use a gradient."
        }
    }
    if (-not (Test-Path -LiteralPath $icon)) {
        $makerIcon = Join-Path $root "make_icon.py"
        if (Test-Path -LiteralPath $makerIcon) {
            & $venvPy $makerIcon | Out-Null
            if ($LASTEXITCODE -ne 0 -or -not (Test-Path -LiteralPath $icon)) { throw "Could not generate app.ico." }
            Write-Ok "generated app.ico"
        }
    }

    # --- 4. Shortcuts ----------------------------------------------------
    if ($NoShortcuts) {
        Write-Step "Shortcuts skipped (-NoShortcuts)"
    } else {
        Write-Step "Shortcuts"
        $shell = New-Object -ComObject WScript.Shell
        $wscript = Join-Path $env:SystemRoot "System32\wscript.exe"
        if (-not (Test-Path -LiteralPath $wscript)) { $wscript = "wscript.exe" }

        $desktopLnk = Join-Path ([Environment]::GetFolderPath("Desktop")) "Spotify Lyrics Overlay.lnk"
        $lnk = $shell.CreateShortcut($desktopLnk)
        $lnk.TargetPath = $wscript
        $lnk.Arguments = '"' + $launch + '"'
        $lnk.WorkingDirectory = $root
        $lnk.Description = "Spotify Lyrics Overlay"
        if (Test-Path -LiteralPath $icon) { $lnk.IconLocation = "$icon,0" }
        $lnk.Save()
        Write-Ok "Desktop shortcut: $desktopLnk"

        # Same one-line UTF-16 launcher the app's own "Start with Windows"
        # writes: absolute paths, so it works from the Startup folder.
        $startupVbs = Join-Path ([Environment]::GetFolderPath("Startup")) "SpotifyLyricsOverlay.vbs"
        $venvPyw = Join-Path $venv "Scripts\pythonw.exe"
        $runCommand = '"' + $venvPyw + '" "' + (Join-Path $root "main.py") + '"'
        $vbsLine = 'CreateObject("WScript.Shell").Run "' + $runCommand.Replace('"', '""') + '", 0, False' + "`r`n"
        [System.IO.File]::WriteAllText($startupVbs, $vbsLine, [System.Text.Encoding]::Unicode)
        Write-Ok "Start with Windows: $startupVbs"
    }

    # --- 5. Launch -------------------------------------------------------
    if ($NoLaunch) {
        Write-Step "Launch skipped (-NoLaunch)"
    } else {
        Write-Step "Starting the overlay"
        Start-Process -FilePath "wscript.exe" -ArgumentList ('"' + $launch + '"')
        Write-Note "It runs in the background; look for its icon in the system tray."
    }

    Write-Host ""
    Write-Host "Done. Spotify Lyrics Overlay is ready." -ForegroundColor Green
    Write-Host "  * Tray icon: left-click show/hide (unlocks when locked), double-click lock, right-click menu"
    Write-Host "  * Hotkeys: Ctrl+Shift+L lock toggle, Ctrl+Alt+L unlock + show, Ctrl+Shift+Q quit"
    Write-Host "  * Design: right-click the unlocked card, or tray icon > Design (shape, theme, picture folder, size, effects, layer)"
    Write-Host "  * Settings, logs and dropped pictures: $env:LOCALAPPDATA\SpotifyLyricsOverlay"

    exit 0
} catch {
    Write-Host ""
    Write-Host "Install failed: $($_.Exception.Message)" -ForegroundColor Red
    exit 1
}
