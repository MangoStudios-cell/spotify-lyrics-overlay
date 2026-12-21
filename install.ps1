# Spotify Lyrics Overlay - one-command installer for Windows.
#
# From a terminal inside this folder:
#   powershell -NoProfile -ExecutionPolicy Bypass -File .\install.ps1
#
# What it does:
#   1. Finds Python 3.10+ (tries winget if missing)
#   2. Creates .venv and installs the packages in requirements.txt
#      (plus the optional call-caption extras in requirements-voice.txt)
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

# When the hosted one-line installer runs us as a child process it sets
# SLO_PROGRESS_FILE; write "percent|fraction|headline|detail|line|next" so the
# loading screen can animate the real install progress. Harmless when unset.
function Write-InstallProgress(
    [double]$Percent,
    [double]$Frac,
    [string]$Headline,
    [string]$Detail,
    [string]$Line,
    [string]$Next
) {
    $path = $env:SLO_PROGRESS_FILE
    if (-not $path) { return }
    try {
        $inv = [System.Globalization.CultureInfo]::InvariantCulture
        $text = [string]::Format($inv, '{0:0.##}|{1:0.###}|{2}|{3}|{4}|{5}', $Percent, $Frac, $Headline, $Detail, $Line, $Next)
        $tmp = $path + '.tmp'
        [System.IO.File]::WriteAllText($tmp, $text, (New-Object System.Text.UTF8Encoding($false)))
        Move-Item -LiteralPath $tmp -Destination $path -Force -ErrorAction SilentlyContinue
    } catch {
        # progress display is best-effort only
    }
}

# Returns an array like @("python") or @("py", "-3") or a full exe path
# array, or $null when no working Python 3.10+ is found.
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
                if ([int]::TryParse(("" + ($out | Select-Object -First 1)).Trim(), [ref]$ver) -and $ver -ge 310) {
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
    Write-InstallProgress 2 -1 "Preparing Python" "Checking for Python 3.10+" "Preparing the Python environment" "Installing dependencies"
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
        Write-InstallProgress 24 1 "Python environment ready" "Using existing .venv" "Preparing the Python environment" "Installing dependencies"
    } else {
        Write-InstallProgress 6 -1 "Looking for Python" "Checking installed Python versions" "Preparing the Python environment" "Installing dependencies"
        $py = Find-BasePython
        if (-not $py -and -not $NoWinget) {
            Write-Note "Python 3.10+ not found; trying winget (this can take a minute)..."
            Write-InstallProgress 9 -1 "Installing Python" "winget is installing Python 3.12 (this can take a minute)" "Preparing the Python environment" "Installing dependencies"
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
            throw "Python 3.10+ was not found. Install it from https://www.python.org/downloads/ (tick 'Add python.exe to PATH' and 'py launcher'), reopen the terminal and run this command again."
        }
        Write-Note "creating .venv with: $($py -join ' ')"
        Write-InstallProgress 16 -1 "Creating the environment" "python -m venv .venv" "Preparing the Python environment" "Installing dependencies"
        $code = Invoke-Python $py @("-m", "venv", $venv)
        if ($code -ne 0 -or -not (Test-Path -LiteralPath $venvPy)) {
            throw "Could not create the Python environment (.venv). If Python was just installed, reopen the terminal and try again."
        }
        Write-Ok "created .venv"
        Write-InstallProgress 24 1 "Python environment ready" "Created .venv" "Preparing the Python environment" "Installing dependencies"
    }

    # --- 2. Packages -----------------------------------------------------
    Write-Step "Dependencies"
    $probe = "import PySide6.QtWidgets, PySide6.QtMultimedia, requests, numpy, mutagen, winrt.windows.media.control"
    $code = 1
    try {
        & $venvPy -c $probe 2>$null | Out-Null
        $code = $LASTEXITCODE
    } catch {
        $code = 1
    }
    if ($code -eq 0) {
        Write-Ok "packages already installed"
        Write-InstallProgress 58 1 "Dependencies ready" "Packages already installed" "Installing dependencies" "Finalizing installation"
    } else {
        Write-Note "Installing packages (one-time download, can take a minute)..."
        Write-InstallProgress 30 -1 "Installing dependencies" "Updating pip" "Installing dependencies" "Finalizing installation"
        & $venvPy -m pip install --disable-pip-version-check --quiet --upgrade pip
        if ($LASTEXITCODE -ne 0) { throw "Could not update pip." }
        Write-InstallProgress 40 -1 "Installing dependencies" "PySide6, requests, numpy, mutagen, winrt (one-time download)" "Installing dependencies" "Finalizing installation"
        & $venvPy -m pip install --disable-pip-version-check --quiet -r (Join-Path $root "requirements.txt")
        if ($LASTEXITCODE -ne 0) { throw "Installing requirements.txt failed (check the internet connection and try again)." }
        Write-InstallProgress 54 -1 "Installing dependencies" "Checking the imports" "Installing dependencies" "Finalizing installation"
        & $venvPy -c $probe 2>$null | Out-Null
        if ($LASTEXITCODE -ne 0) { throw "Packages installed but the import check still fails." }
        Write-Ok "packages installed"
        Write-InstallProgress 58 1 "Dependencies installed" "PySide6, requests, numpy, mutagen, winrt ready" "Installing dependencies" "Finalizing installation"
    }

    # Optional call-caption extras (local speech-to-text + call-audio loopback).
    $voiceReq = Join-Path $root "requirements-voice.txt"
    # Check for the packages without importing them together: faster-whisper's
    # native stack can set the thread's COM mode before uiautomation/comtypes
    # initializes, which would make a combined import fail even when installed.
    $voiceProbe = "import importlib.util as u, sys; sys.exit(0 if all(u.find_spec(n) for n in ('soundcard', 'faster_whisper', 'uiautomation')) else 1)"
    $voiceOk = $false
    if (Test-Path -LiteralPath $voiceReq) {
        $voiceOk = $true
        try {
            & $venvPy -c $voiceProbe 2>$null | Out-Null
            if ($LASTEXITCODE -ne 0) { $voiceOk = $false }
        } catch { $voiceOk = $false }
        if (-not $voiceOk) {
            Write-Note "Installing call-caption extras (faster-whisper, soundcard; optional one-time download)..."
            Write-InstallProgress 60 -1 "Installing call-caption extras" "Optional: faster-whisper + soundcard (local speech-to-text)" "Installing dependencies" "Finalizing installation"
            & $venvPy -m pip install --disable-pip-version-check --quiet -r $voiceReq
            if ($LASTEXITCODE -eq 0) {
                $voiceOk = $true
                try {
                    & $venvPy -c $voiceProbe 2>$null | Out-Null
                    if ($LASTEXITCODE -ne 0) { $voiceOk = $false }
                } catch { $voiceOk = $false }
            }
        }
    }
    if ($voiceOk) {
        Write-Ok "call captions ready (speech model downloads on first use; audio stays local)"
    } else {
        Write-Note "[warn] Optional call-caption extras were not installed; the overlay still works without them."
    }
    Write-InstallProgress 63 1 "Dependencies ready" "Ready to generate app files" "Finalizing installation" "Starting the overlay"

    # --- 3. Generated app files -----------------------------------------
    Write-Step "App files"
    Write-InstallProgress 64 -1 "Generating app files" "Checking bundled pictures and icons" "Finalizing installation" "Starting the overlay"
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
    Write-InstallProgress 76 -1 "Creating shortcuts" "Desktop + Start with Windows" "Finalizing installation" "Starting the overlay"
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
        Write-InstallProgress 92 -1 "Starting the overlay" "Launching in the system tray" "Finalizing installation" "Done"
        Start-Process -FilePath "wscript.exe" -ArgumentList ('"' + $launch + '"')
        Write-Note "It runs in the background; look for its icon in the system tray."
    }
    Write-InstallProgress 100 1 "Installation complete" "Ready to use" "Finishing up" "Done"

    Write-Host ""
    Write-Host "Done. Spotify Lyrics Overlay is ready." -ForegroundColor Green
    Write-Host "  * Tray icon: left-click show/hide (unlocks when locked), double-click lock, right-click menu"
    Write-Host "  * Hotkeys: Ctrl+Shift+L lock toggle, Ctrl+Alt+L unlock + show, Ctrl+Shift+Q quit"
    Write-Host "  * Design: right-click the unlocked card, or tray icon > Design / Preferences (themes, album art, typography, look codes)"
    Write-Host "  * Search & Play: tray icon > Playback > Search & Play songs (free, no ads)"
    Write-Host "  * Call captions: tray icon > Lyrics > Call captions (Discord presence)"
    Write-Host "  * Settings, logs and dropped pictures: $env:LOCALAPPDATA\SpotifyLyricsOverlay"

    exit 0
} catch {
    Write-Host ""
    Write-Host "Install failed: $($_.Exception.Message)" -ForegroundColor Red
    exit 1
}
