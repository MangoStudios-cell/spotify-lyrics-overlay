# Spotify Lyrics Overlay

Live, time-synced lyrics in a small always-on-top widget in the corner of your screen. Works with **Spotify**, **Apple Music**, **SoundCloud**, **YouTube Music**, and any other player that shows up in the Windows media controls (SMTC). No login, no API keys, no browser tab needed: it reads the track and playback position from the Windows media session and fetches synced `.lrc` lyrics from [LRCLIB](https://lrclib.net).

## Install on Windows (one line)

Copy and paste this into **PowerShell**, **Windows Terminal** or **cmd**:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -EncodedCommand JABFAHIAcgBvAHIAQQBjAHQAaQBvAG4AUAByAGUAZgBlAHIAZQBuAGMAZQAgAD0AIAAnAFMAdABvAHAAJwAKAFcAcgBpAHQAZQAtAEgAbwBzAHQAIAAnAEQAbwB3AG4AbABvAGEAZABpAG4AZwAgAFMAcABvAHQAaQBmAHkAIABMAHkAcgBpAGMAcwAgAE8AdgBlAHIAbABhAHkALgAuAC4AJwAKACQAegAgAD0AIABKAG8AaQBuAC0AUABhAHQAaAAgACQAZQBuAHYAOgBUAEUATQBQACAAJwBzAGwAbwBfAGQAbwB3AG4AbABvAGEAZAAuAHoAaQBwACcACgAkAGQAIAA9ACAASgBvAGkAbgAtAFAAYQB0AGgAIAAkAGUAbgB2ADoAVABFAE0AUAAgACcAcwBsAG8AXwBkAG8AdwBuAGwAbwBhAGQAJwAKAEkAbgB2AG8AawBlAC0AVwBlAGIAUgBlAHEAdQBlAHMAdAAgAC0AVQByAGkAIAAnAGgAdAB0AHAAcwA6AC8ALwBnAGkAdABoAHUAYgAuAGMAbwBtAC8ATQBhAG4AZwBvAFMAdAB1AGQAaQBvAHMALQBjAGUAbABsAC8AcwBwAG8AdABpAGYAeQAtAGwAeQByAGkAYwBzAC0AbwB2AGUAcgBsAGEAeQAvAHIAZQBsAGUAYQBzAGUAcwAvAGwAYQB0AGUAcwB0AC8AZABvAHcAbgBsAG8AYQBkAC8AcwBwAG8AdABpAGYAeQAtAGwAeQByAGkAYwBzAC0AbwB2AGUAcgBsAGEAeQAuAHoAaQBwACcAIAAtAE8AdQB0AEYAaQBsAGUAIAAkAHoAIAAtAFUAcwBlAEIAYQBzAGkAYwBQAGEAcgBzAGkAbgBnAAoAJABhAGMAdAB1AGEAbAAgAD0AIAAoAEcAZQB0AC0ARgBpAGwAZQBIAGEAcwBoACAALQBMAGkAdABlAHIAYQBsAFAAYQB0AGgAIAAkAHoAIAAtAEEAbABnAG8AcgBpAHQAaABtACAAUwBIAEEAMgA1ADYAKQAuAEgAYQBzAGgALgBUAG8ATABvAHcAZQByAEkAbgB2AGEAcgBpAGEAbgB0ACgAKQAKAGkAZgAgACgAJABhAGMAdAB1AGEAbAAgAC0AbgBlACAAJwA5ADgAYwAzADIAZAAxADEAMgBlADQAOAA2ADQAMwA2AGEAMAAzAGIANgBjAGYAYQAwAGUAYgA0ADgAZAA1AGEAOAAwAGIANgBkADcAYwBiADEAYwA3ADAAMgAzAGUAMQA0ADIAMQBhADIANgA4ADUAMQA2ADYAYwAyADYAOQA2ACcAKQAgAHsAIABSAGUAbQBvAHYAZQAtAEkAdABlAG0AIAAtAEwAaQB0AGUAcgBhAGwAUABhAHQAaAAgACQAegAgAC0ARgBvAHIAYwBlACAALQBFAHIAcgBvAHIAQQBjAHQAaQBvAG4AIABTAGkAbABlAG4AdABsAHkAQwBvAG4AdABpAG4AdQBlADsAIAB0AGgAcgBvAHcAIAAnAEMAaABlAGMAawBzAHUAbQAgAG0AaQBzAG0AYQB0AGMAaAA6ACAAdABoAGUAIABkAG8AdwBuAGwAbwBhAGQAIAB3AGEAcwAgAGMAbwByAHIAdQBwAHQAZQBkACAAbwByACAAdABoAGUAIAB6AGkAcAAgAGEAdAAgAHQAaABlACAAVQBSAEwAIABjAGgAYQBuAGcAZQBkAC4AJwAgAH0ACgBSAGUAbQBvAHYAZQAtAEkAdABlAG0AIAAtAEwAaQB0AGUAcgBhAGwAUABhAHQAaAAgACQAZAAgAC0AUgBlAGMAdQByAHMAZQAgAC0ARgBvAHIAYwBlACAALQBFAHIAcgBvAHIAQQBjAHQAaQBvAG4AIABTAGkAbABlAG4AdABsAHkAQwBvAG4AdABpAG4AdQBlAAoARQB4AHAAYQBuAGQALQBBAHIAYwBoAGkAdgBlACAALQBMAGkAdABlAHIAYQBsAFAAYQB0AGgAIAAkAHoAIAAtAEQAZQBzAHQAaQBuAGEAdABpAG8AbgBQAGEAdABoACAAJABkACAALQBGAG8AcgBjAGUACgAkAGkAbgBzAHQAYQBsAGwAZQByACAAPQAgACgARwBlAHQALQBDAGgAaQBsAGQASQB0AGUAbQAgAC0ATABpAHQAZQByAGEAbABQAGEAdABoACAAJABkACAALQBSAGUAYwB1AHIAcwBlACAALQBGAGkAbAB0AGUAcgAgAGkAbgBzAHQAYQBsAGwALgBwAHMAMQAgAHwAIABTAGUAbABlAGMAdAAtAE8AYgBqAGUAYwB0ACAALQBGAGkAcgBzAHQAIAAxACkALgBGAHUAbABsAE4AYQBtAGUACgBpAGYAIAAoAC0AbgBvAHQAIAAkAGkAbgBzAHQAYQBsAGwAZQByACkAIAB7ACAAdABoAHIAbwB3ACAAJwBUAGgAZQAgAHoAaQBwACAAZABpAGQAIABuAG8AdAAgAGMAbwBuAHQAYQBpAG4AIABpAG4AcwB0AGEAbABsAC4AcABzADEALgAnACAAfQAKACMAIABJAG4AcwB0AGEAbABsACAAaQBuAHQAbwAgAGEAIABzAHQAYQBiAGwAZQAgAHAAZQByAC0AdQBzAGUAcgAgAGYAbwBsAGQAZQByACAAKABuAG8AdAAgACUAVABFAE0AUAAlACkAIABzAG8AIABzAGgAbwByAHQAYwB1AHQAcwAgAGEAbgBkACAAdABoAGUACgAjACAAUwB0AGEAcgB0AC0AdwBpAHQAaAAtAFcAaQBuAGQAbwB3AHMAIABlAG4AdAByAHkAIABrAGUAZQBwACAAdwBvAHIAawBpAG4AZwAgAGEAZgB0AGUAcgAgAHQAZQBtAHAAIABjAGwAZQBhAG4AdQBwACAAYQBuAGQAIAB1AHAAZABhAHQAZQBzAC4ACgAkAGQAZQBzAHQAIAA9ACAASgBvAGkAbgAtAFAAYQB0AGgAIAAkAGUAbgB2ADoATABPAEMAQQBMAEEAUABQAEQAQQBUAEEAIAAnAFAAcgBvAGcAcgBhAG0AcwBcAFMAcABvAHQAaQBmAHkATAB5AHIAaQBjAHMATwB2AGUAcgBsAGEAeQAnAAoATgBlAHcALQBJAHQAZQBtACAALQBJAHQAZQBtAFQAeQBwAGUAIABEAGkAcgBlAGMAdABvAHIAeQAgAC0AUABhAHQAaAAgACQAZABlAHMAdAAgAC0ARgBvAHIAYwBlACAAfAAgAE8AdQB0AC0ATgB1AGwAbAAKAEcAZQB0AC0AQwBpAG0ASQBuAHMAdABhAG4AYwBlACAAVwBpAG4AMwAyAF8AUAByAG8AYwBlAHMAcwAgAC0ARgBpAGwAdABlAHIAIAAiAE4AYQBtAGUAPQAnAHAAeQB0AGgAbwBuAHcALgBlAHgAZQAnACIAIAB8ACAAVwBoAGUAcgBlAC0ATwBiAGoAZQBjAHQAIAB7ACAAJABfAC4AQwBvAG0AbQBhAG4AZABMAGkAbgBlACAALQBhAG4AZAAgACQAXwAuAEMAbwBtAG0AYQBuAGQATABpAG4AZQAgAC0AbABpAGsAZQAgACIAKgAkAGQAZQBzAHQAKgAiACAAfQAgAHwAIABGAG8AcgBFAGEAYwBoAC0ATwBiAGoAZQBjAHQAIAB7ACAAUwB0AG8AcAAtAFAAcgBvAGMAZQBzAHMAIAAtAEkAZAAgACQAXwAuAFAAcgBvAGMAZQBzAHMASQBkACAALQBGAG8AcgBjAGUAIAAtAEUAcgByAG8AcgBBAGMAdABpAG8AbgAgAFMAaQBsAGUAbgB0AGwAeQBDAG8AbgB0AGkAbgB1AGUAIAB9AAoAUwB0AGEAcgB0AC0AUwBsAGUAZQBwACAALQBNAGkAbABsAGkAcwBlAGMAbwBuAGQAcwAgADUAMAAwAAoAQwBvAHAAeQAtAEkAdABlAG0AIAAtAFAAYQB0AGgAIAAoAEoAbwBpAG4ALQBQAGEAdABoACAAKABTAHAAbABpAHQALQBQAGEAdABoACAALQBQAGEAcgBlAG4AdAAgACQAaQBuAHMAdABhAGwAbABlAHIAKQAgACcAKgAnACkAIAAtAEQAZQBzAHQAaQBuAGEAdABpAG8AbgAgACQAZABlAHMAdAAgAC0AUgBlAGMAdQByAHMAZQAgAC0ARgBvAHIAYwBlAAoAUgBlAG0AbwB2AGUALQBJAHQAZQBtACAALQBMAGkAdABlAHIAYQBsAFAAYQB0AGgAIAAkAHoAIAAtAEYAbwByAGMAZQAgAC0ARQByAHIAbwByAEEAYwB0AGkAbwBuACAAUwBpAGwAZQBuAHQAbAB5AEMAbwBuAHQAaQBuAHUAZQAKAFIAZQBtAG8AdgBlAC0ASQB0AGUAbQAgAC0ATABpAHQAZQByAGEAbABQAGEAdABoACAAJABkACAALQBSAGUAYwB1AHIAcwBlACAALQBGAG8AcgBjAGUAIAAtAEUAcgByAG8AcgBBAGMAdABpAG8AbgAgAFMAaQBsAGUAbgB0AGwAeQBDAG8AbgB0AGkAbgB1AGUACgAjACAAUgB1AG4AIAB0AGgAZQAgAGkAbgBzAHQAYQBsAGwAZQByACAAaQBuACAAaQB0AHMAIABvAHcAbgAgAFAAbwB3AGUAcgBTAGgAZQBsAGwAIAB3AGkAdABoACAALQBFAHgAZQBjAHUAdABpAG8AbgBQAG8AbABpAGMAeQAgAEIAeQBwAGEAcwBzACwAIABzAG8AIABpAHQACgAjACAAcwB0AGkAbABsACAAdwBvAHIAawBzACAAdwBoAGUAbgAgAHQAaABpAHMAIABzAGMAcgBpAHAAdAAgAHcAYQBzACAAcABhAHMAdABlAGQAIABpAG4AdABvACAAYQAgAFIAZQBzAHQAcgBpAGMAdABlAGQAIABzAGUAcwBzAGkAbwBuACAAKABlAC4AZwAuAAoAIwAgACIAaQByAG0AIAAuAC4ALgAgAHwAIABpAGUAeAAiACAAdAB5AHAAZQBkACAAcwB0AHIAYQBpAGcAaAB0ACAAaQBuAHQAbwAgAGEAIABuAG8AcgBtAGEAbAAgAFcAaQBuAGQAbwB3AHMAIABQAG8AdwBlAHIAUwBoAGUAbABsACAAcAByAG8AbQBwAHQAKQAuAAoAJgAgAHAAbwB3AGUAcgBzAGgAZQBsAGwALgBlAHgAZQAgAC0ATgBvAFAAcgBvAGYAaQBsAGUAIAAtAEUAeABlAGMAdQB0AGkAbwBuAFAAbwBsAGkAYwB5ACAAQgB5AHAAYQBzAHMAIAAtAEYAaQBsAGUAIAAoAEoAbwBpAG4ALQBQAGEAdABoACAAJABkAGUAcwB0ACAAJwBpAG4AcwB0AGEAbABsAC4AcABzADEAJwApAAoAZQB4AGkAdAAgACQATABBAFMAVABFAFgASQBUAEMATwBEAEUA
```

The installer downloads the latest release zip, verifies its SHA-256, unpacks it into `%LOCALAPPDATA%\Programs\SpotifyLyricsOverlay`, creates a private Python environment (uses your installed Python 3.9+ or installs one with `winget` if missing), installs the packages, adds the Desktop shortcut and the Start-with-Windows entry, and starts the overlay silently in the background (tray icon).

- **Update**: run the same line again. It stops the running copy, replaces the app files and launches the new version; your settings, lyrics cache and dropped pictures in `%LOCALAPPDATA%\SpotifyLyricsOverlay` are kept.
- **Uninstall**: in `%LOCALAPPDATA%\Programs\SpotifyLyricsOverlay` run `powershell -NoProfile -ExecutionPolicy Bypass -File .\uninstall.ps1` (add `-Purge` to also delete the app folder, its `.venv` and your overlay data).
- **Releases page** (direct zip download): https://github.com/MangoStudios-cell/spotify-lyrics-overlay/releases/latest

**From a copy of this project folder on the PC** (for development or if you cloned the repo):

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\install.ps1
```

`install.ps1` sets everything up in place (`.venv`, packages, generated assets, Desktop shortcut + Start-with-Windows entry, silent launch). Add `-NoLaunch`, `-NoShortcuts` or `-NoWinget` to skip a step.

**For the maintainer: publishing a new version**

1. `powershell -NoProfile -ExecutionPolicy Bypass -File .\package.ps1` rebuilds `dist\spotify-lyrics-overlay.zip` and `dist\install-online.ps1` (checksum of that zip baked in), and prints the encoded friend one-liner.
2. Paste that printed one-liner into the `powershell` block at the top of this README (README is not stored inside the zip, so editing it does not change the zip's SHA-256) and commit.
3. Create a release with both files:
   ```powershell
   gh release create v1.0.0 .\dist\spotify-lyrics-overlay.zip .\dist\install-online.ps1 --repo MangoStudios-cell/spotify-lyrics-overlay --title "Spotify Lyrics Overlay v1.0.0" --notes "What's new..."
   ```
   The `/releases/latest/download/...` link inside `install-online.ps1` always serves the newest release.

Shorter alternative: `irm 'https://github.com/MangoStudios-cell/spotify-lyrics-overlay/releases/latest/download/install-online.ps1' | iex` — paste it straight into Windows PowerShell, PowerShell 7 or a terminal (the script runs `install.ps1` in a child PowerShell with `-ExecutionPolicy Bypass` and is served without a BOM, so the default `Restricted` policy does not block it). Some security tools block remote `irm ... | iex`, which is why the encoded command above is the primary one.

**Uninstall from a terminal:** `powershell -NoProfile -ExecutionPolicy Bypass -File .\uninstall.ps1` stops the overlay and removes the shortcuts (add `-Purge` to also delete `.venv`, the project folder and `%LOCALAPPDATA%\SpotifyLyricsOverlay`). See section 10.

## Features

- **Always-on-top floating widget**: frameless, rounded, semi-transparent card anchored to the bottom-right corner with a 24 px margin. It uses a no-activate tool window, so it never steals focus or shows up in Alt-Tab / the taskbar.
- **Two shapes**: a rounded-square now-playing card (default, 300x300) with track header, live equalizer and progress bar, or the original wide bar strip (460x76). Switch any time from the menu.
- **Free resize + size presets**: while unlocked, drag the striped bottom-right corner handle to resize. The square card keeps its 1:1 aspect (240-640 px); the bar resizes freely (320-920 x 64-150 px). The menu also has **Size** presets: Small (0.8x), Medium (1.0x), Large (1.3x), Extra large (1.6x). Each shape remembers its own size.
- **Lock (click-through) with easy unlock**: `Ctrl+Shift+L` toggles lock/unlock; `Ctrl+Alt+L` always unlocks and shows the controls. When unlocked, drag the widget anywhere with the left mouse button (position is remembered) and a brighter accent-colored border plus the corner resize grip show it is unlocked. When locked, a small padlock glyph shows it is click-through, and a tray balloon reminds you how to unlock.
- **Tray icon**: left-click shows/hides the lyrics (or unlocks when locked); double-click toggles lock; right-click opens the category menu **Playback / Lock / Design / Lyrics / App / Quit**. Startup shows a balloon explaining the click/right-click behavior.
- **Themes, custom colors and pictures**: Midnight, Graphite, Spotify Green, Ocean, Plum, Ember, **Custom color…** (opens the color wheel / `QColorDialog`), or **Picture folder…**. The picture action creates and opens `%LOCALAPPDATA%\SpotifyLyricsOverlay\pictures\` in Explorer and shows the bundled procedural meadow until you drop an image in — **drag any PNG, JPG, WEBP, BMP or GIF into that folder and the overlay applies it automatically** within about a second (no dialog needed). The newest dropped image wins; deleting it falls back to the bundled meadow (`assets\meadow.png`). Pictures are cover-cropped, cached, downscaled once and darkened by a readability scrim. Six accent colors drive the border, equalizer, accent pill, glow and progress bar.
- **Effects**: **Glow text** (default on) adds a soft accent halo behind the current lyric glyphs and a glow around the progress head; **Aurora background** slowly rotates and mixes the card gradient (only while playing and animations are not Off, frozen on pause).
- **Layer modes**: **Normal** (other windows can cover it), **Always on top** (default, re-asserted every 8 s), or **Always on top (aggressive)** (re-asserted every second and on track/line changes and foreground-window changes, with a short settle delay). Re-asserts use `SWP_NOACTIVATE`, never steal focus, are skipped while a menu/dialog is open, and are suppressed when Windows reports a D3D exclusive-fullscreen app.
- **Karaoke word-fill animation (default)**: the current lyric lights up in time with the song — unsung text stays dimmed and the sung prefix fills with a bright accent gradient clipped exactly to the glyphs (works line-by-line across wrapped lyrics). A glowing leading edge with a pulsing accent spark travels along the line while it is being sung, the sung glyphs get the accent halo when Glow is on, and on each line change the old line flips out upward while the new line springs in with a slight rise, scale and tilt and the next lyric eases up from below. Also available in the **Animation** menu: `Slide + shimmer` (classic outgoing-line glide + spring pop + glyph-shaped shimmer), `Fade`, and `Off` for instant line changes.
- **Media controls**: pause/play, stop, next/previous and system volume up/down/mute, from the right-click menu, the tray menu or hotkeys.
- **Live sync from any player**: track, artist, playback position and play/pause state come from Windows SMTC (the same source as the Windows media flyout). **All media apps** mode is on by default: it follows whichever app is actually playing — Spotify desktop, Apple Music, SoundCloud or YouTube Music in Chrome/Edge, and so on — preferring the system's current session when several are playing. Turn it off under **App ▸ All media apps** to follow Spotify only. Existing installs are upgraded to this mode automatically.
- **Free synced lyrics**: LRCLIB only, with smart matching (exact lookup, search fallback, cleaned titles) and caching in memory and on disk, so a song is fetched once.
- **Auto track switching**: when the next song starts, the old lyrics are dropped immediately, the track title/artist is shown while the new lyrics load, and late responses for the previous song are ignored. `CHANGING` (Spotify's between-song handover) counts as playing, so the widget does not blink between tracks.
- **Auto hide**: while locked (click-through), it fades out 2.5 s after playback stops or the player is closed. While unlocked it stays on screen even when paused, so the card can always be seen, dragged and right-clicked.
- **Clean look**: crisp white current line, dimmed next line, subtle text shadow for readability over bright games, wrapping then elision for long lines.
- **Lightweight and smooth**: the background card and karaoke/lyric text layers are shaped once and cached as pixmaps, so a karaoke frame is just a few blits and a clip (about 0.5-0.7 ms of painting per frame instead of 2-3 ms). The animation timer is coarse (20 Hz during the steady word-fill sweep, ~30 Hz only during a line-change spring, 60 Hz for fades) and **stops by itself** when the fill reaches the target, when paused, or when hidden; paused/hidden = no painting at all.
- **Tray menu + hotkeys**: everything above, plus lyric offset nudge, "All media apps (Spotify, Apple Music, SoundCloud, browsers)", "Start with Windows", "Pin tray icon in taskbar…", reload lyrics and quit.

## 1. Requirements

- Windows 10 (1809 or newer) or Windows 11
- Python 3.9 - 3.13 (tested on 3.12) with `venv`
- Spotify desktop, Apple Music, SoundCloud (browser or app), or any other player that exposes Windows media controls
- Internet access the first time a song is looked up (after that it is cached locally)

## 2. First-time setup

Easiest: paste the one-line installer from the top of this file (`install.ps1` does everything below plus shortcuts and launch).

Or do it by hand:

```powershell
cd "C:\Users\e_jac\OneDrive\Documents\Default Project\spotify-lyrics-overlay"
python -m venv .venv
.\.venv\Scripts\pip install -r requirements.txt
```

Packages installed: `PySide6-Essentials` (Qt widgets), `requests` (LRCLIB HTTP), and the `winrt-*` packages for the Windows media-session API. No API keys or accounts.

Optional smoke test with a console log:

```powershell
.\.venv\Scripts\python.exe main.py --debug
```

## 3. Everyday use (no terminal)

On this PC everything below is already set up:

- **Desktop shortcut**: `Spotify Lyrics Overlay` on your desktop. Double-click it; nothing flashes on screen, the app just appears in the system tray (look in the `^` overflow area). A second double-click does nothing because a single-instance guard is built in.
- **Starts with Windows**: already enabled. A tiny silent launcher lives at
  `%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup\SpotifyLyricsOverlay.vbs`.
  Toggle it any time from the tray menu: **Start with Windows**.
- **Silent launcher**: `launch.vbs` in the project folder does the same as the shortcuts (runs `pythonw.exe main.py` with no console window).

To recreate the desktop shortcut on another PC:

```powershell
$s = New-Object -ComObject WScript.Shell
$lnk = $s.CreateShortcut("$([Environment]::GetFolderPath('Desktop'))\Spotify Lyrics Overlay.lnk")
$lnk.TargetPath = "wscript.exe"
$lnk.Arguments = '"' + (Resolve-Path .\launch.vbs).Path + '"'
$lnk.WorkingDirectory = (Get-Location).Path
$lnk.IconLocation = (Resolve-Path .\app.ico).Path
$lnk.Save()
```

Or make the exe (section 6) and point the shortcut at it.

## 4. Controls

| Hotkey | Action |
| --- | --- |
| `Ctrl+Shift+L` | Toggle lock / click-through (unlocked = draggable, resizable + right-click menu) |
| `Ctrl+Alt+L` | **Unlock and show the controls** (always works, no toggle guessing) |
| `Ctrl+Alt+Space` | Play / pause |
| `Ctrl+Alt+Right` / `Ctrl+Alt+Left` | Next / previous track |
| `Ctrl+Alt+Up` / `Ctrl+Alt+Down` | System volume up / down |
| `Ctrl+Alt+M` | Mute system volume |
| `Ctrl+Shift+[` | Lyrics 0.1 s earlier |
| `Ctrl+Shift+]` | Lyrics 0.1 s later |
| `Ctrl+Shift+Q` | Quit |

Tray icon: **left-click** shows/hides the lyrics (and if the overlay is locked, a click unlocks and shows it instead of hiding); **double-click** toggles lock (unlocking also shows the card); **right-click** opens the category menu. A single click is briefly delayed so double-clicks never hide the card first.

The same menu opens from the tray icon and from a **right-click on the widget while it is unlocked** (a locked widget is click-through, so right-clicks pass to the app underneath; press `Ctrl+Shift+L` or `Ctrl+Alt+L` first):

- **Now playing** (read-only)
- **Playback** ▸ Play/Pause, Next track, Previous track, Stop, Volume up / Volume down / Mute
- **Lock** ▸ Lock (click-through) `Ctrl+Shift+L`, Unlock + show controls `Ctrl+Alt+L`
- **Design** ▸
  - **Shape**: Square (rounded card) / Bar (wide strip)
  - **Theme**: Midnight, Graphite, Spotify Green, Ocean, Plum, Ember, Custom color (color wheel)…, Picture folder… (opens the folder and shows the bundled meadow until an image is dropped in); **Open picture folder (drag an image in)** reopens it any time; when Picture is active also "Use bundled meadow picture" (if your own image is showing) and "Clear picture (back to Midnight)"
  - **Accent**: Sky, Spotify Green, Pink, Amber, Violet, White
  - **Animation**: Karaoke (live word fill) / Slide + shimmer / Fade / Off
  - **Background opacity**: 40% / 55% / 70% / 85%
  - **Size**: Small (0.8x) / Medium (1.0x) / Large (1.3x) / Extra large (1.6x)
  - **Effects**: Glow text, Aurora background
  - **Layer**: Normal (other windows can cover) / Always on top / Always on top (aggressive)
  - **Show progress bar**, **Show song info**, **Reset position**
- **Lyrics** ▸ Lyrics offset (-0.1 s / +0.1 s / Reset, current value shown), **Reload lyrics**
- **App** ▸ All media apps (Spotify, Apple Music, SoundCloud, browsers) (on by default; uncheck for Spotify only), Start with Windows, Pin tray icon in taskbar… (opens Taskbar settings), **Quit** `Ctrl+Shift+Q`

Choice menus show exactly one checkmark (shape, theme, accent, animation, opacity, size, layer).

> On non-US keyboards `[` and `]` are the `VK_OEM_4` / `VK_OEM_6` keys; the tray menu works regardless.

## 5. How it works

1. `spotify.py` runs a background thread that polls the Windows SMTC sessions every 0.5 s (playback status, timeline position, track metadata - about 1.5 ms per poll). In **All media apps** mode it looks at every session: a playing session wins, the system's current session breaks ties, then changing/paused sessions with a title, and stale titleless/closed sessions are ignored. The position is extrapolated between polls with `time.monotonic()`.
2. `lyrics.py` looks the track up on LRCLIB (`/api/get`, then `/api/search` fallbacks) in a worker thread, parses the LRC timestamps (multiple timestamps per line, `[offset:]` tags), and caches the result in `%LOCALAPPDATA%\SpotifyLyricsOverlay\lyrics-cache`. Browser/SoundCloud titles like `Artist - Song` or titles without an artist are split and cleaned (`(Official Video)`, `- Official Audio`, etc.) automatically.
3. `main.py` runs a 50 ms tick that picks the current line by binary search, triggers the line-change animation only when the line changes, feeds the karaoke fill with the fraction of the current line already sung (from the next LRC timestamp), and hides the widget 2.5 s after a pause or when no player session exists.
4. `overlay.py` is the Qt widget: custom-painted rounded card, Win32 extended styles for click-through, drag + corner-resize handling when unlocked, themes/custom colors/pictures, glow/aurora effects, and the z-order re-assert helper. Wrapped text and the static card chrome are cached; karaoke rows keep a cached dim pixmap and a cached bright pixmap per line, and each frame only clips/blits the bright one at the fill edge.
5. `main.py` also runs the layer timer (every 8 s, or 1 s in aggressive mode) and re-asserts the topmost band on track/line changes, foreground-window changes (aggressive), and after showing. Re-asserts are skipped while a popup/modal is open and while Windows reports an exclusive-fullscreen D3D app; they never activate the overlay.
6. `hotkeys.py` registers global hotkeys with `RegisterHotKey` on the GUI thread (no window handle, so each press arrives once) and handles `WM_HOTKEY` through a Qt native event filter.

If a track has no synced lyrics on LRCLIB (or while lyrics are loading), the widget shows the song title and artist instead.

## 6. Configuration

Settings are stored in `%LOCALAPPDATA%\SpotifyLyricsOverlay\settings.json`:

| Key | Default | Meaning |
| --- | --- | --- |
| `x`, `y` | bottom-right | Last dragged position (logical pixels) |
| `locked` | `false` | Click-through enabled (first launch is unlocked so the card is visible; lock it when happy) |
| `shape` | `"square"` | `square` (300x300 card) or `bar` (460x76 strip) |
| `theme` | `"midnight"` | Theme id (`midnight`, `graphite`, `forest`, `ocean`, `plum`, `ember`, `meadow`), `custom` when `custom_bg` is set, or `picture` for the picture background |
| `custom_bg` | `null` | Custom background color as `#rrggbb` |
| `custom_image` | `null` | Path to the active user picture (normally a file inside `%LOCALAPPDATA%\SpotifyLyricsOverlay\pictures\`); `null` with theme `picture` uses the bundled `assets/meadow.png` |
| `accent` | `"sky"` | Accent color id |
| `bg_opacity` | `0.58` | Card background opacity (0.15 - 0.95); for pictures it controls the scrim darkness |
| `animation` | `"karaoke"` | `karaoke` (time-synced word fill; default), `signature` (slide + shimmer), `fade` or `off` |
| `glow` | `true` | Glow text effect (current-line halo + progress-head glow) |
| `aurora` | `false` | Aurora background effect (animated gradient while playing) |
| `layer` | `"topmost"` | `normal`, `topmost` or `aggressive` |
| `show_progress` | `true` | Show the song progress bar |
| `show_title` | `true` | Show the track header (square shape) |
| `offset_ms` | `0` | Global lyric timing offset |
| `any_media_app` | `true` | Follow every SMTC player (Spotify, Apple Music, SoundCloud, browsers...). Set to `false` for Spotify only. Installations from before v1.1 are migrated automatically (`settings_version: 2`) |
| `settings_version` | `2` | Settings schema version (controls the one-time multi-app upgrade) |
| `square_width`, `square_height` | `null` | Last size of the square card (kept 1:1) |
| `bar_width`, `bar_height` | `null` | Last size of the bar strip |

Delete the file to reset. The lyrics cache lives next to it in `lyrics-cache\`. Your dropped background images live in `pictures\` (watched every 1.2 s while the app runs; deleting the active image switches back to the bundled meadow).

## 7. Background script / standalone exe

**Background script (already the default):** `launch.vbs` starts `pythonw.exe main.py` with no window. To start it with Windows, enable **Start with Windows** in the tray (it writes a silent `.vbs` into your Startup folder).

**Standalone exe with PyInstaller:**

```powershell
.\.venv\Scripts\pip install pyinstaller
.\build-exe.ps1
```

The script produces `dist\SpotifyLyricsOverlay\SpotifyLyricsOverlay.exe` (windowed, with `app.ico` and the bundled `assets\meadow.png` via `--add-data`). Copy that folder anywhere and point a shortcut at the exe; Python is no longer needed at runtime. `--onedir` starts fastest; swap to `--onefile` in `build-exe.ps1` if you prefer a single (slower-starting) file.

## 8. Performance (measured on this PC)

Before/after the v1.1.0 optimization, rendering one 80%-progress karaoke frame offscreen (60-frame average):

| Shape | Background | Glow | Before | After |
| --- | --- | --- | --- | --- |
| square | picture | on | 2.86 ms | **0.74 ms** |
| square | midnight | on | 1.82 ms | **0.73 ms** |
| bar | picture | on | 2.65 ms | **0.60 ms** |
| bar | midnight | on | 2.47 ms | **0.55 ms** |

- Painting is now ~4x cheaper (cached chrome + cached shaped lyric pixmaps), the karaoke timer runs at 20 Hz steady / ~30 Hz during line changes, the equalizer timer no longer adds a second repaint source during karaoke, and the animation timer stops when there is nothing to animate.
- CPU: near zero while paused/hidden, low single-digit percent during a karaoke line on a typical desktop.
- RAM: ~60-90 MB working set (PySide6/Qt runtime) plus a ~10 MB launcher process when started through the venv's `pythonw.exe`.
- Network: one small LRCLIB request per new song; zero for cached songs.

## 9. Troubleshooting

- **First thing to try**: double-click `run-debug.bat` in the project folder. It opens a console, starts the overlay with full logging, and leaves any error on screen. `diagnose.bat` writes `diagnose.txt` (environment, Spotify media session, overlay window position, logs) for sharing.
- **Nothing shows up**: check the system tray (`^` overflow) - if the icon is there the app is running. While **locked** the widget only appears during playback; press `Ctrl+Alt+L` (unlock + show) or left-click the tray icon to bring it back. If the tray icon is missing, the app is not running: launch the desktop shortcut again and, if it still does not appear, read `error.log` in the project folder (fatal startup errors are also shown in a message box).
- **Locked and cannot unlock**: press `Ctrl+Alt+L` (always unlocks and shows the card), `Ctrl+Shift+L` (toggles), left-click the tray icon (unlocks when locked), or right-click the tray icon and choose **Lock ▸ Unlock + show controls**. When you lock, a tray balloon reminds you of these. A small padlock glyph sits in the bottom-right corner of a locked card.
- **An older copy is still running**: launching a second time does nothing by design. Press `Ctrl+Shift+Q` to quit the old instance, then relaunch so the current code is loaded.
- **Apple Music / SoundCloud / YouTube Music shows nothing or the wrong track**: make sure **App ▸ All media apps** is checked (it is on by default). The player must expose Windows media controls — Spotify desktop, Apple Music for Windows, and SoundCloud/YouTube Music playing in Edge or Chrome do; a browser tab that is muted or hasn't started playback yet may not report a session. When several apps are playing at once the one Windows lists as the current media session wins.
- **No lyrics for a song**: LRCLIB is community-sourced; some tracks (covers, game OSTs, local files) have no synced lyrics. The widget shows title/artist instead. For browser/SoundCloud titles the app already tries `Artist - Song` splits and strips suffixes like `(Official Video)` or `- Official Audio`.
- **Lyrics feel early/late**: nudge with `Ctrl+Shift+[` / `Ctrl+Shift+]` (saved globally).
- **Hotkey does nothing**: another app may own the combination; the tray menu has the same actions.
- **Over a game / other windows**: works over borderless-windowed games and most overlays. Use **Design ▸ Layer** to pick **Normal**, **Always on top** (default), or **Always on top (aggressive)** (re-checks every second and when the foreground window, track or lyric line changes). No desktop overlay can appear above a true **exclusive-fullscreen** game (it bypasses the Windows compositor and `SHQueryUserNotificationState` reports `QUNS_RUNNING_D3D_FULL_SCREEN`); the app detects that state and skips pointless re-asserts. Switch the game to borderless windowed. Anti-cheat protected games may block all external overlays.
- **Picture theme / the picture button**: choose **Design ▸ Theme ▸ Picture folder…** — it opens `%LOCALAPPDATA%\SpotifyLyricsOverlay\pictures\` in Explorer (creating it if needed) and switches to the bundled meadow. Drag an image file into that window; the overlay detects it automatically and uses it as the background. Use **Open picture folder (drag an image in)** to reopen the folder any time. Non-images and unreadable files are ignored; if you delete the active image the overlay uses the next image in the folder or falls back to the bundled meadow (`assets\meadow.png`, regenerate with `make_meadow.py`). Pictures only apply with the Picture theme; `bg_opacity` controls how dark the readability scrim is.
- **Start with Windows does not work**: check that `%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup\SpotifyLyricsOverlay.vbs` exists and Windows Script Host is not disabled by policy; you can also run `.venv\Scripts\pythonw.exe main.py` from a shortcut directly.
- **Debug logging**: `.\.venv\Scripts\python.exe main.py --debug` prints track, lyric and visibility changes.

## 10. Uninstall

From a terminal in the app folder:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\uninstall.ps1
```

Stops the running overlay, removes the Desktop shortcut and the Start-with-Windows entry, and keeps your project files and settings.

Add `-Purge` to also delete `.venv`, the project folder itself, and `%LOCALAPPDATA%\SpotifyLyricsOverlay` (settings, lyrics cache, dropped pictures):

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\uninstall.ps1 -Purge
```

Or by hand: quit from the tray (`Ctrl+Shift+Q`), delete the Desktop shortcut and `%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup\SpotifyLyricsOverlay.vbs`, then delete the `spotify-lyrics-overlay` folder and optionally `%LOCALAPPDATA%\SpotifyLyricsOverlay`.

## Files

| File | Purpose |
| --- | --- |
| `main.py` | Entry point: controller, tray icon/menu, hotkeys, lyrics worker, layer timer, picture-folder watcher, startup toggle |
| `overlay.py` | Widget painting, animation, themes/pictures, glow/aurora, click-through styles, drag + corner resize, z-order layer logic |
| `spotify.py` | SMTC polling thread |
| `lyrics.py` | LRCLIB client, LRC parser, caches |
| `hotkeys.py` | Global hotkeys |
| `settings.py` | Settings, lyrics-cache and watched pictures-folder paths |
| `assets/meadow.png` | Bundled picture-background image (procedural meadow) |
| `make_meadow.py` | Regenerates `assets/meadow.png` |
| `install.ps1` | One-command terminal installer (Python + `.venv` + packages + shortcuts + silent launch) |
| `uninstall.ps1` | Terminal uninstaller; `-Purge` also removes data, `.venv` and the folder |
| `package.ps1` | Builds `dist\spotify-lyrics-overlay.zip` + `dist\install-online.ps1` (release asset with the zip's SHA-256 baked in) and prints the shareable one-line install command |
| `LICENSE` | MIT license |
| `launch.vbs` | Silent launcher (no console) |
| `run-debug.bat` | Double-clickable launcher with a visible console + log |
| `diagnose.py` / `diagnose.bat` | Writes `diagnose.txt` (syntax, imports, SMTC session, window state, logs) |
| `make_icon.py` | Regenerates `app.ico` |
| `build-exe.ps1` | PyInstaller build script |
| `requirements.txt` | Python dependencies |

## License

MIT — see [LICENSE](LICENSE).
