# Spotify Lyrics Overlay

Live, time-synced lyrics in a small always-on-top widget in the corner of your screen. Works with **Spotify**, **Apple Music**, **SoundCloud**, **YouTube Music**, and any other player that shows up in the Windows media controls (SMTC). No login, no API keys, no browser tab needed: it reads the track and playback position from the Windows media session and fetches synced `.lrc` lyrics from [LRCLIB](https://lrclib.net).

**v1.4.0 adds "everywhere" support**: better lyric matching for YouTube and browser playback (cleans channel names like `Artist - Topic`, `ArtistVEVO` and `Official Artist Channel`, splits and searches title-only variants when the uploader isn't the artist), a **Playback ▸ Open now playing in YouTube (browser)** action, and an **Open in YouTube** button in Search & Play (opens a normal YouTube search in your default browser — the overlay never downloads or streams YouTube video). The v1.3.1 smooth-frame pacing and the v1.3.0 features are included.

**v1.3.1** smooths animation frame pacing with one shared 30 fps timer (60 fps show/hide fades, slower ambient rate for aurora/equalizer only) and cuts per-frame paint cost (cached text eliding, once-a-second picture stat). No feature or settings changes.

**v1.3.0 adds** an ad-free built-in song search & player (Audius full tracks, Deezer/Apple previews, local files), album-art cards with automatic accent colors, a full **Preferences** window, shareable theme look codes, dual-language translated lyrics, per-app lyric offsets with tap-to-sync, manual lyric search + local `.lrc` folders, background picture polish, **Call captions ("Discord presence")** that transcribe call audio locally and label who is speaking, an optional audio-reactive meter, snap-to-corner + hide-in-fullscreen, an update checker, an unsigned standalone exe, and a CI test suite.

## Install on Windows (one line)

Copy and paste this into **PowerShell**, **Windows Terminal** or **cmd**:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -EncodedCommand JABFAHIAcgBvAHIAQQBjAHQAaQBvAG4AUAByAGUAZgBlAHIAZQBuAGMAZQAgAD0AIAAnAFMAdABvAHAAJwAKAFsATgBlAHQALgBTAGUAcgB2AGkAYwBlAFAAbwBpAG4AdABNAGEAbgBhAGcAZQByAF0AOgA6AFMAZQBjAHUAcgBpAHQAeQBQAHIAbwB0AG8AYwBvAGwAIAA9ACAAWwBOAGUAdAAuAFMAZQBjAHUAcgBpAHQAeQBQAHIAbwB0AG8AYwBvAGwAVAB5AHAAZQBdADoAOgBUAGwAcwAxADIACgBJAG4AdgBvAGsAZQAtAEUAeABwAHIAZQBzAHMAaQBvAG4AIAAoAEkAbgB2AG8AawBlAC0AUgBlAHMAdABNAGUAdABoAG8AZAAgACcAaAB0AHQAcABzADoALwAvAGcAaQB0AGgAdQBiAC4AYwBvAG0ALwBNAGEAbgBnAG8AUwB0AHUAZABpAG8AcwAtAGMAZQBsAGwALwBzAHAAbwB0AGkAZgB5AC0AbAB5AHIAaQBjAHMALQBvAHYAZQByAGwAYQB5AC8AcgBlAGwAZQBhAHMAZQBzAC8AbABhAHQAZQBzAHQALwBkAG8AdwBuAGwAbwBhAGQALwBpAG4AcwB0AGEAbABsAC0AbwBuAGwAaQBuAGUALgBwAHMAMQAnACkA
```

The installer shows a custom animated loading screen in the terminal (a Spotify-style mark, a karaoke lyric box where each step sweeps in like a sung line, a live progress bar and step tracker), downloads the latest release zip, verifies its SHA-256, unpacks it into `%LOCALAPPDATA%\Programs\SpotifyLyricsOverlay`, creates a private Python environment (uses your installed Python 3.10+ or installs one with `winget` if missing), installs the packages, adds the Desktop shortcut and the Start-with-Windows entry, and starts the overlay silently in the background (tray icon). When output is redirected or the terminal is too small it falls back to plain progress lines.

- **Update**: run the same line again. It stops the running copy, replaces the app files and launches the new version; your settings, lyrics cache and dropped pictures in `%LOCALAPPDATA%\SpotifyLyricsOverlay` are kept.
- **Uninstall**: in `%LOCALAPPDATA%\Programs\SpotifyLyricsOverlay` run `powershell -NoProfile -ExecutionPolicy Bypass -File .\uninstall.ps1` (add `-Purge` to also delete the app folder, its `.venv` and your overlay data).
- **Releases page** (direct zip download): https://github.com/MangoStudios-cell/spotify-lyrics-overlay/releases/latest

**From a copy of this project folder on the PC** (for development or if you cloned the repo):

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\install.ps1
```

`install.ps1` sets everything up in place (`.venv`, packages, generated assets, Desktop shortcut + Start-with-Windows entry, silent launch). Add `-NoLaunch`, `-NoShortcuts` or `-NoWinget` to skip a step.

**For the maintainer: publishing a new version**

1. `powershell -NoProfile -ExecutionPolicy Bypass -File .\package.ps1` rebuilds `dist\spotify-lyrics-overlay.zip` and `dist\install-online.ps1` (from `install-online.template.ps1`, with the zip's SHA-256 baked in) and prints the short encoded friend one-liner.
2. Paste that printed one-liner into the `powershell` block at the top of this README (README is not stored inside the zip, so editing it does not change the zip's SHA-256) and commit.
3. Create a release with both files:
   ```powershell
   gh release create v1.0.0 .\dist\spotify-lyrics-overlay.zip .\dist\install-online.ps1 --repo MangoStudios-cell/spotify-lyrics-overlay --title "Spotify Lyrics Overlay v1.0.0" --notes "What's new..."
   ```
   The `/releases/latest/download/...` link inside `install-online.ps1` always serves the newest release.

Shorter alternative: `irm 'https://github.com/MangoStudios-cell/spotify-lyrics-overlay/releases/latest/download/install-online.ps1' | iex` — paste it straight into Windows PowerShell, PowerShell 7 or a terminal. Both forms fetch the same hosted `install-online.ps1` (served without a BOM, 100% ASCII so Windows PowerShell 5.1 decodes it correctly), which runs `install.ps1` in a child PowerShell with `-ExecutionPolicy Bypass`, so the default `Restricted` policy does not block it. The encoded command is the primary one because it needs no quoting and behaves the same in PowerShell, Windows Terminal and cmd. The hosted script is ~34 KB (it carries the loading-screen renderer), so the encoded command only embeds a tiny bootstrap that downloads and runs it.

## What's new in v1.4.0

- **YouTube + browser playback lookups.** Browser sessions often report the YouTube uploader channel as the artist (`Artist - Topic`, `ArtistVEVO`, `Artist - Official Artist Channel`). Those decorations are now stripped, and the lyric lookup retries with the cleaned artist; if that still fails it falls back to title-only searches and scores hits by title + duration (or exact track/artist matches when a title holds "Artist - Song" / "Song - Artist"). New titles with `Official Video`, `Lyrics`, `4K`, `Topic` etc. are cleaned too.
- **Open now playing in YouTube.** Tray icon → **Playback ▸ Open now playing in YouTube (browser)** hands the current title + artist to a YouTube search in your default browser — for whatever app the overlay is following (Spotify, YouTube, SoundCloud, Apple Music, a browser tab). It only opens the browser page; the overlay does not download, rip or stream YouTube media and shows no ads of its own.
- **Open in YouTube in Search & Play.** The Search & Play window has a new **Open in YouTube** button next to *Open source page*: select any result and it opens a normal YouTube search for that track in your browser.
- **Same smooth performance for every app.** Frame pacing, paint caching and visual behaviour are in the overlay itself, so they apply equally to Spotify, YouTube/browser tabs, SoundCloud, Apple Music and built-in playback. Added controller/search tests for browser sessions, channel-artist cleanup, title-only fallback and the YouTube actions.

## What's new in v1.3.1

- **Smoother motion.** All continuous animation (karaoke sweep, line-change slides, aurora, square equalizer, audio-reactive glow) now runs from one 30 fps high-precision timer instead of two drifting timers; on Windows the old coarse timer was really firing at 16 fps, so the karaoke fill looked stepped and line changes stuttered. Show/hide fades still run at ~60 fps, and aurora/equalizer-only motion drops to a quiet ~15 fps ambient rate. The timer stops completely when paused or idle.
- **Cheaper frames.** Repeated elided lyric/title strings are cached per font/size, and the background picture file is re-checked once a second instead of every frame (per-frame paint cost roughly 11-20% lower in benchmarks).
- **Everything from v1.3.0** (below) is unchanged; your settings, caches, pictures and look codes carry over automatically.

## What's new in v1.3.0

- **Built-in Search & Play (free, no ads).** Tray icon → **Playback ▸ Search & Play songs…** searches Audius (full independent tracks), Deezer and Apple iTunes (official 30-second previews) in parallel, interleaved, plus your local Music folder (MP3/M4A/FLAC/OGG/WAV… with tags, embedded cover art and sidecar `.lrc`). Results show cover art, source and duration; double-click plays right in the overlay with synced lyrics, karaoke and translations. No accounts, keys or stream rippers.
- **Call captions ("Discord presence").** Tray icon → **Lyrics ▸ Call captions (Discord presence)** (or **Open Call captions window…** in Preferences → Call captions). The PC listens to call audio via WASAPI loopback (so friends are heard even if your headphones are broken) plus your microphone (always labelled **You**) and shows real-time speaker-labelled captions in the overlay. Speech is transcribed **locally** with `faster-whisper` (tiny.en by default; model downloaded once on first use into `%LOCALAPPDATA%\SpotifyLyricsOverlay\models`); nothing is uploaded. Friends are identified by real Discord names through Windows UI Automation when available, otherwise clustered by voice into Friend 1, Friend 2… slots you can rename. Echo duplicates between mic and loopback are filtered; partial captions appear while someone is still talking.
- **Album art + auto accent.** Album covers from the media session or built-in player show in Square mode (Off, Card, Small, Full/Backdrop) and can pick the widget's accent colour automatically from the artwork.
- **Preferences window.** Tray icon → **Preferences…** (or App menu) with five tabs — Look, Background, Lyrics, Playback and Call captions — covering font picker, text scale, line spacing, live preview and every new option in one place.
- **Shareable look codes.** Design ▸ **Shareable look codes** copies a compact `SLO1-…` code (or saves/loads a `.slo` file / plain JSON) containing shape, theme, accent, typography, effects and polish — never your position, offsets or folders. Paste a code into any install to reproduce the design.
- **Local `.lrc` folders + manual lyric search.** Drop `Artist - Title.lrc` (or `Title.lrc`) into `%LOCALAPPDATA%\SpotifyLyricsOverlay\lyrics\` for instant offline lyrics, or search LRCLIB + local files by hand with **Lyrics ▸ Find lyrics…** and pin the right match (`lyric-overrides`).
- **Dual-language lyrics.** Choose a translation language in Preferences; each current line shows its machine translation (MyMemory, cached on disk, sent line-by-line batches).
- **Per-app lyric offsets + tap-to-sync.** **Lyrics ▸ This app's offset** nudges timing per playback app; **Tap-to-sync…** (`Ctrl+Shift+T`) listens for the Space bar on the beat and stores the sync correction for the current track.
- **Background polish & typography.** Blur, dim, fit (cover/contain), crop focus, slideshow of pictures in the folder, plus font family, text scale and line spacing — all with live preview.
- **Snap, hide in fullscreen, audio-reactive meter.** Snap to screen corners / reset in Design ▸ Snap position; optionally hide while a game/app is fullscreen; optional WASAPI loopback loudness/bass meter animates glow and aurora.
- **Update checker + update install.** App ▸ **Check for updates** (silent daily check in the background too) compares `version.py` with GitHub Releases and offers to run the hosted one-line installer in a new console.
- **Tests + CI + standalone exe.** `pytest tests` covers settings migration, presets, lyrics, music sources/local library, translation, updater, artwork, audio reactive, captions, overlay rendering and controller flows; GitHub Actions runs them on `windows-latest`. `build-exe.ps1` produces an unsigned standalone `SpotifyLyricsOverlay.exe` (attached to releases; no code-signing certificate is configured, so Windows SmartScreen may warn).

### Previous highlights (v1.2.0)

- **Smoother line changes in Karaoke mode**: the finished line lifts and dissolves, the incoming line springs into the first row with a scale pop and glyph-shaped shimmer.
- **Post-line completion flourish**: a short white/mint shimmer sweeps across the finished line and the accent pill pulses once, then rests.
- **Custom installer loading screen** in the terminal with a Spotify-style mark, karaoke lyric box, progress bar and step tracker.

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
- **Karaoke word-fill animation (default)**: the current lyric lights up in time with the song — unsung text stays dimmed and the sung prefix fills with a bright accent gradient clipped exactly to the glyphs (works line-by-line across wrapped lyrics). A glowing leading edge with a pulsing accent spark travels along the line while it is being sung, and the sung glyphs get the accent halo when Glow is on. When the line finishes, a short white/mint shimmer sweeps across it and the accent pill pulses once (so a held note or instrumental gap never looks frozen). On each line change the finished line lifts and dissolves, the next line springs up from the second row into the first with a scale pop and a glyph-shaped shimmer, and the following line eases up from below. Also available in the **Animation** menu: `Slide + shimmer` (classic outgoing-line glide + spring pop + glyph-shaped shimmer), `Fade`, and `Off` for instant line changes.
- **Media controls**: pause/play, stop, next/previous and system volume up/down/mute, from the right-click menu, the tray menu or hotkeys.
- **Live sync from any player**: track, artist, playback position and play/pause state come from Windows SMTC (the same source as the Windows media flyout). **All media apps** mode is on by default: it follows whichever app is actually playing — Spotify desktop, Apple Music, SoundCloud or YouTube Music in Chrome/Edge, and so on — preferring the system's current session when several are playing. Turn it off under **App ▸ All media apps** to follow Spotify only. Existing installs are upgraded to this mode automatically.
- **Free synced lyrics**: LRCLIB only, with smart matching (exact lookup, search fallback, cleaned titles) and caching in memory and on disk, so a song is fetched once.
- **Auto track switching**: when the next song starts, the old lyrics are dropped immediately, the track title/artist is shown while the new lyrics load, and late responses for the previous song are ignored. `CHANGING` (Spotify's between-song handover) counts as playing, so the widget does not blink between tracks.
- **Auto hide**: while locked (click-through), it fades out 2.5 s after playback stops or the player is closed. While unlocked it stays on screen even when paused, so the card can always be seen, dragged and right-clicked.
- **Clean look**: crisp white current line, dimmed next line, subtle text shadow for readability over bright games, wrapping then elision for long lines.
- **Lightweight and smooth**: the background card and karaoke/lyric text layers are shaped once and cached as pixmaps, so a karaoke frame is just a few blits and a clip (about 0.5-0.9 ms of painting per frame instead of 2-3 ms), and elided text is cached per font/size. One high-precision frame timer drives every continuous motion: **~30 fps** while lyrics move (karaoke sweep, line-change spring, completion shimmer), **~60 fps** for show/hide fades, and a quiet **~15 fps ambient** rate when only aurora or the square equalizer is moving. It **stops by itself** when paused, hidden or settled; paused/hidden = no painting at all. The shimmer only draws glyph paths for the ~0.4 s it is sweeping. Artwork, translations, audio-reactive meter and call-caption recognition run on background threads and only redraw when their data actually changes.
- **Built-in search & play** (Playback menu): Audius full tracks, Deezer 30-second previews, Apple iTunes previews and local audio files, played through Qt Multimedia's `QMediaPlayer` and shown in the overlay with the same karaoke engine. Every result has *Open source page* and *Open in YouTube* (a browser search — no ripping or downloading); **Playback ▸ Open now playing in YouTube (browser)** does the same for whatever app is currently playing.
- **Call captions ("Discord presence")** (Lyrics menu): local WASAPI loopback + microphone transcription with real-time speaker labels ("You", friend names or renameable Friend N slots).
- **Customisation in v1.3**: album art (card/small/full backdrop) with auto accent, Preferences (font, text scale, line spacing, live preview), blur/dim/fit/crop focus/slideshow picture polish, snap-to-corner, hide-in-fullscreen, translation language, per-app offsets, tap-to-sync, shareable look codes.
- **Tray menu + hotkeys**: everything above, plus lyric offset nudge, "All media apps (Spotify, Apple Music, SoundCloud, browsers)", "Start with Windows", "Pin tray icon in taskbar…", "Check for updates", Preferences…, reload lyrics and quit.

## 1. Requirements

- Windows 10 (1809 or newer) or Windows 11
- Python 3.10 - 3.13 (tested on 3.12) with `venv`
- Spotify desktop, Apple Music, SoundCloud (browser or app), or any other player that exposes Windows media controls
- Internet access the first time a song or cover is looked up (after that it is cached locally)
- Optional for Call captions: `faster-whisper`, `soundcard`, `uiautomation` from `requirements-voice.txt`; the speech model downloads once on first use

## 2. First-time setup

Easiest: paste the one-line installer from the top of this file (`install.ps1` does everything below plus shortcuts and launch).

Or do it by hand:

```powershell
cd "C:\Users\e_jac\OneDrive\Documents\Default Project\spotify-lyrics-overlay"
python -m venv .venv
.\.venv\Scripts\pip install -r requirements.txt
.\.venv\Scripts\pip install -r requirements-voice.txt   # optional: call captions + audio-reactive meter
```

Packages installed: `PySide6-Essentials` (Qt widgets) and `PySide6-Addons` (Qt Multimedia for built-in playback), `requests` (LRCLIB/translation providers), `numpy` + `mutagen` (audio signatures and local-file tags/covers), and the `winrt-*` packages for the Windows media-session API. Optional extras (`requirements-voice.txt`): `faster-whisper`, `soundcard`, `uiautomation` for local call captions. No API keys or accounts.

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
| `Ctrl+Shift+T` | Tap-to-sync lyrics: tap Space on the beat while listening (press again / wait 20 s to save) |
| `Ctrl+Shift+Q` | Quit |

Tray icon: **left-click** shows/hides the lyrics (and if the overlay is locked, a click unlocks and shows it instead of hiding); **double-click** toggles lock (unlocking also shows the card); **right-click** opens the category menu. A single click is briefly delayed so double-clicks never hide the card first.

The same menu opens from the tray icon and from a **right-click on the widget while it is unlocked** (a locked widget is click-through, so right-clicks pass to the app underneath; press `Ctrl+Shift+L` or `Ctrl+Alt+L` first):

- **Now playing** (read-only)
- **Playback** ▸ Play/Pause, Next track, Previous track, Stop, **Search & Play songs… (free, no ads)**, Stop built-in player, Volume up / Volume down / Mute
- **Lock** ▸ Lock (click-through) `Ctrl+Shift+L`, Unlock + show controls `Ctrl+Alt+L`
- **Design** ▸
  - **Shape**: Square (rounded card) / Bar (wide strip)
  - **Theme**: Midnight, Graphite, Spotify Green, Ocean, Plum, Ember, Custom color (color wheel)…, Picture folder… (opens the folder and shows the bundled meadow until an image is dropped in); **Open picture folder (drag an image in)** reopens it any time; when Picture is active also "Use bundled meadow picture" (if your own image is showing) and "Clear picture (back to Midnight)"
  - **Accent**: Sky, Spotify Green, Pink, Amber, Violet, White, **Match artwork automatically**
  - **Animation**: Karaoke (live word fill) / Slide + shimmer / Fade / Off
  - **Background opacity**: 40% / 55% / 70% / 85%
  - **Size**: Small (0.8x) / Medium (1.0x) / Large (1.3x) / Extra large (1.6x)
  - **Effects**: Glow text, Aurora background, **Audio-reactive glow (loopback meter)**, audio sensitivity
  - **Album art**: Off, Card (cover + text), Small thumb, Full backdrop (blurred cover), **Choose a custom picture…**, **Clear custom picture**
  - **Background polish**: Blur strength, Dim, Fit (Cover / Contain), Crop focus X/Y, Slideshow of folder pictures
  - **Layer**: Normal (other windows can cover) / Always on top / Always on top (aggressive)
  - **Snap position**: Top-left / Top-right / Bottom-left / Bottom-right / Center, **Reset position**
  - **Show progress bar**, **Show song info**
  - **Shareable look codes**: Copy look code (also a Start button in Preferences), Save look file…, Load look file…, Import look code…
- **Lyrics** ▸
  - **Lyrics offset**: -0.1 s / +0.1 s / Reset offset (global)
  - **This app's offset**: -0.1 s / +0.1 s / Reset for the currently playing app (per-app correction)
  - **Tap-to-sync…** `Ctrl+Shift+T`: tap Space on the beat while listening; saves after 20 s or a second press
  - **Translation (dual language)**: Off or any language (second line under the lyric, cached locally)
  - **Call captions (Discord presence)**: toggle live call captions; opens the Call captions window
  - **Reload lyrics**, **Find lyrics… (manual search)**, **Open local .lrc lyrics folder**, **Clear saved lyric pick for this track**
- **App** ▸ **Preferences…** (five tabs: Look, Background, Lyrics, Playback, Call captions), All media apps (Spotify, Apple Music, SoundCloud, browsers) (on by default; uncheck for Spotify only), Hide while a game/app is fullscreen, Start with Windows, Pin tray icon in taskbar… (opens Taskbar settings), **Check for updates** (shows the current version; installs via the hosted one-line installer when a newer release exists), **Quit** `Ctrl+Shift+Q`

Notes on the v1.3 windows:

- **Search & Play songs…** searches Audius (full tracks), Deezer (30 s previews), Apple iTunes (30 s previews) and your local Music folder in parallel; play/pause/next/previous/volume/seek from the panel or hotkeys; the overlay then shows the built-in player's track, lyrics, karaoke and translations. Only free, keyless, ad-free sources are used - no accounts, no stream rippers, nothing uploaded.
- **Preferences** edits every Look/Background/Lyrics/Playback/Captions option live with a preview card (font picker, text scale, line spacing, picture blur/dim/fit/focus/slideshow, translation language, per-app offsets, caption model/microphone, look-code copy/paste).
- **Call captions ("Discord presence")** listens to two streams locally while on: WASAPI loopback of your output device (friends in Discord - this works even when your headphones are silent/broken, because Windows still renders the call audio) and your microphone (always shown as **You**). Speech is transcribed on this PC with `faster-whisper` (tiny.en by default; the model downloads once into `models\`), never uploaded. Friends are labelled with real Discord names when Windows accessibility exposes the active speaker, otherwise by clustered voice (Friend 1, Friend 2…); rename any speaker in the Call captions window and the label is remembered. Duplicate mic/loopback echoes are filtered. The window also shows runtime/status, lets you pick the model and microphone, start/stop, and copy recent captions.

Choice menus show exactly one checkmark (shape, theme, accent, animation, opacity, size, layer).

> On non-US keyboards `[` and `]` are the `VK_OEM_4` / `VK_OEM_6` keys; the tray menu works regardless.

## 5. How it works

1. `spotify.py` runs a background thread that polls the Windows SMTC sessions every 0.5 s (playback status, timeline position, track metadata - about 1.5 ms per poll). In **All media apps** mode it looks at every session: a playing session wins, the system's current session breaks ties, then changing/paused sessions with a title, and stale titleless/closed sessions are ignored. The position is extrapolated between polls with `time.monotonic()`.
2. `lyrics.py` looks the track up on LRCLIB (`/api/get`, then `/api/search` fallbacks) in a worker thread, parses the LRC timestamps (multiple timestamps per line, `[offset:]` tags), and caches the result in `%LOCALAPPDATA%\SpotifyLyricsOverlay\lyrics-cache`. Browser/SoundCloud titles like `Artist - Song` or titles without an artist are split and cleaned (`(Official Video)`, `- Official Audio`, etc.) automatically.
3. `main.py` runs a 50 ms tick that picks the current line by binary search, triggers the line-change animation only when the line changes, feeds the karaoke fill with the fraction of the current line already sung (from the next LRC timestamp), and hides the widget 2.5 s after a pause or when no player session exists.
4. `overlay.py` is the Qt widget: custom-painted rounded card, Win32 extended styles for click-through, drag + corner-resize handling when unlocked, themes/custom colors/pictures, glow/aurora effects, and the z-order re-assert helper. Wrapped text and the static card chrome are cached; karaoke rows keep a cached dim pixmap and a cached bright pixmap per line, and each frame only clips/blits the bright one at the fill edge.
5. `main.py` also runs the layer timer (every 8 s, or 1 s in aggressive mode) and re-asserts the topmost band on track/line changes, foreground-window changes (aggressive), and after showing. Re-asserts are skipped while a popup/modal is open and while Windows reports an exclusive-fullscreen D3D app; they never activate the overlay.
6. `hotkeys.py` registers global hotkeys with `RegisterHotKey` on the GUI thread (no window handle, so each press arrives once) and handles `WM_HOTKEY` through a Qt native event filter. Tap-to-sync registers a transient `Ctrl+Shift+Space` hotkey that is released as soon as the sync is saved.
7. Built-in **Search & Play** (`search_ui.py`, `music.py`) queries Audius, Deezer and Apple iTunes concurrently and interleaves results, merges local audio files (mutagen tags + embedded covers + sidecar `.lrc`), and plays through `MusicPlayer` (Qt Multimedia). While the built-in player is active it wins over SMTC playback; the same `Playback` shape feeds the lyric engine, artwork, translation and hotkeys.
8. **Album art + auto accent** (`artwork.py`): covers come from the built-in track, the SMTC thumbnail or a downloaded cover (cached in `artwork\`); the dominant vivid hue is extracted and lifted for readability when auto accent is on.
9. **Translations** (`translate.py`): the current lyric lines are translated by MyMemory in line-joined batches (short lines batched, long ones split), cached per track on disk, and the translated line is shown as the secondary line. Failures quietly hide the second line.
10. **Call captions** (`call_captions.py`): a background thread records WASAPI loopback of the default output plus the chosen microphone, trims by RMS energy, groups speech into phrase segments (live partial lines while a friend is still talking, up to 8 s), runs faster-whisper locally (CPU int8), clusters voices by pitch/brightness into Friend 1…N slots, applies optional Discord UI Automation names, and filters mic/loopback echo duplicates. The overlay switches to caption mode while on and restores the current lyric line when stopped.
11. **Updates** (`updater.py`): manual or daily GitHub release check; an update launches the hosted one-line installer in a new console (which preserves settings, caches and pictures).
12. **Tests** (`tests/`): offline pytest suite (settings v3 migration, looks, LRC parsing/local files/overrides/search, music providers + local library, translation, updater, artwork, audio reactive, call captions clustering/dedupe/transcription pipeline, overlay rendering, controller flows); `.github/workflows/ci.yml` runs them on `windows-latest`.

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
| `any_media_app` | `true` | Follow every SMTC player (Spotify, Apple Music, SoundCloud, browsers...). Set to `false` for Spotify only. Installations from before v1.1 are migrated automatically (`settings_version: 3`) |
| `settings_version` | `3` | Settings schema version (controls the one-time multi-app upgrade) |
| `square_width`, `square_height` | `null` | Last size of the square card (kept 1:1) |
| `bar_width`, `bar_height` | `null` | Last size of the bar strip |
| `font_family` | `""` | Font family for lyrics (empty = built-in fallback stack) |
| `text_scale` | `1.0` | Lyric text scale (0.8 - 1.4) |
| `line_spacing` | `1.0` | Lyric line spacing (0.85 - 1.35) |
| `bg_blur`, `bg_dim` | `0`, `0.0` | Background picture blur radius (0 - 16 px) and dim overlay (0 - 0.75) |
| `bg_fit` | `"cover"` | Background picture fit: `cover` or `contain` |
| `bg_focus_x`, `bg_focus_y` | `0.5`, `0.5` | Crop focus for the background picture (0.0 - 1.0) |
| `slideshow_seconds` | `0` | Slide through pictures in the folder (0 = off) |
| `artwork_mode` | `"off"` | Album art: `off`, `card`, `small` or `full` |
| `auto_accent` | `false` | Pick the accent colour from the album artwork |
| `audio_reactive` | `false` | Optional WASAPI loopback loudness meter animating glow/aurora |
| `audio_sensitivity` | `1.0` | Audio-reactive sensitivity (0.25 - 3.0) |
| `translation_lang` | `""` | Optional second-language line (e.g. `es`, `ja`, `zh-CN`); empty = off |
| `per_app_offsets` | `{}` | Per-playback-app lyric offsets in milliseconds (keyed by SMTC app id or builtin) |
| `hide_fullscreen` | `false` | Hide the overlay while a game/app is fullscreen |
| `update_check` | `true` | Silent daily GitHub release check (and the manual Check for updates action) |
| `local_music_folder` | `""` | Extra folder of local audio files for Search & Play |
| `call_captions` | `false` | Call captions ("Discord presence") mode on/off |
| `captions_model` | `"tiny.en"` | faster-whisper model: `tiny.en`, `base.en`, `small.en` |
| `captions_mic` | `""` | Microphone name for the "You" stream (empty = system default) |
| `call_speaker_names` | `{}` | Remembered speaker renames (`you` -> name, `voice-1` -> name, ...) |

Delete the file to reset. Data lives next to it: `lyrics-cache\` (LRCLIB results), `lyrics\` (your local `Artist - Title.lrc` files checked first), `lyric-overrides\` (manual lyric picks), `artwork\` (downloaded covers), `translations\` (translation cache), `looks\` (saved `.slo` looks), `models\` (optional speech models) and `pictures\` (dropped background images, watched every 1.2 s while the app runs). Settings, caches and pictures survive updates.

## 7. Background script / standalone exe

**Background script (already the default):** `launch.vbs` starts `pythonw.exe main.py` with no window. To start it with Windows, enable **Start with Windows** in the tray (it writes a silent `.vbs` into your Startup folder).

**Standalone exe with PyInstaller (unsigned):**

```powershell
.\.venv\Scripts\pip install pyinstaller
.\build-exe.ps1              # dist\SpotifyLyricsOverlay\SpotifyLyricsOverlay.exe (one-folder)
.\build-exe.ps1 -OneFile     # dist\SpotifyLyricsOverlay.exe (single file, slower start)
```

The script bundles PySide6 (including QtMultimedia for built-in playback), requests, winrt, the app icon (`app.ico`) and the bundled `assets\meadow.png` into a windowed exe that needs no Python at runtime. Data (settings, caches, pictures, speech models) still lives in `%LOCALAPPDATA%\SpotifyLyricsOverlay`. No code-signing certificate is configured, so the exe is **unsigned** - Windows SmartScreen may show a warning on first run (More info → Run anyway). Prefer the one-line installer if you want automatic dependency updates.

## 8. Performance (measured on this PC)

Before/after the v1.1.0 optimization, rendering one 80%-progress karaoke frame offscreen (60-frame average):

| Shape | Background | Glow | Before | After |
| --- | --- | --- | --- | --- |
| square | picture | on | 2.86 ms | **0.74 ms** |
| square | midnight | on | 1.82 ms | **0.73 ms** |
| bar | picture | on | 2.65 ms | **0.60 ms** |
| bar | midnight | on | 2.47 ms | **0.55 ms** |

- Painting is now ~4x cheaper (cached chrome + cached shaped lyric pixmaps), the karaoke timer runs at 20 Hz steady / ~30 Hz during line changes and the post-line shimmer, the equalizer timer no longer adds a second repaint source during karaoke, and the animation timer stops when there is nothing to animate. Line changes last 0.62 s and the completion shimmer 0.48 s; the glyph sweep runs only during those windows.
- CPU: near zero while paused/hidden, low single-digit percent during a karaoke line on a typical desktop.
- RAM: ~60-90 MB working set (PySide6/Qt runtime) plus a ~10 MB launcher process when started through the venv's `pythonw.exe`.
- Network: one small LRCLIB request per new song; zero for cached songs. v1.3 keeps the same idle behaviour: artwork downloads, translations, update checks, call-caption capture/transcription and the optional audio meter run on background threads and only repaint when their data changes; call captions stop the capture/model threads (`stop()` joins quickly) when the mode is turned off.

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
- **Song search returns nothing**: Audius/Deezer/iTunes are free public endpoints; a temporary outage or a missing internet connection silently drops that source (errors are shown in the search window). Try fewer words, or enable **Local files** and set your Music folder in Preferences.
- **Built-in playback has no sound or does not start**: playback uses Qt Multimedia (`PySide6-Addons`); update the environment with `.\.venv\Scripts\pip install -r requirements.txt`. Some preview streams are 30-second clips by design (Deezer/Apple previews); Audius tracks are full length when available.
- **Call captions say unavailable**: install the optional voice extras with `.\.venv\Scripts\pip install -r requirements-voice.txt` (`faster-whisper`, `soundcard`, `uiautomation`), then restart the app. First use downloads the tiny.en model (~75 MB) into `%LOCALAPPDATA%\SpotifyLyricsOverlay\models`; watch the status in the Call captions window. Friends are heard through WASAPI loopback of your default output device - make sure Discord/output are on a real playback device (not a disconnected virtual cable). Your own voice needs a working microphone selected in the window; captions are processed locally and never uploaded.
- **Friend names show as Friend 1 / Friend 2**: Discord's accessibility tree did not expose the active speaker on your version. Open **Call captions** and rename the voice slots (remembered in settings); the pitch clustering keeps slots reasonably stable for a call, but can move if someone changes voice or audio routing.
- **Audio-reactive glow does nothing**: it needs `soundcard` (optional voices extras) and an active output device while music plays; otherwise the option quietly stays off and is logged once.
- **Check for updates says offline / rate-limited**: GitHub's public API allows limited unauthenticated requests; the manual check reports the error without interrupting playback. Download a new release from the GitHub Releases page if needed.
- **Standalone exe warns about an unknown publisher**: the release exe is unsigned (no code-signing certificate). Use the one-line installer or choose More info → Run anyway if you trust the source.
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
| `main.py` | Entry point: controller, tray icon/menu, hotkeys, lyrics worker, timers (tick/layer/pictures/tooltip), built-in player bridge, artwork/translation/update/captions orchestration, dialog actions, startup toggle |
| `overlay.py` | Widget painting, animation, themes/pictures/album art/typography/polish, caption mode, click-through styles, drag + corner resize, snapping, z-order layer logic |
| `spotify.py` | SMTC polling thread (all media apps) + `Playback` model + thumbnail fetch for the built-in player |
| `lyrics.py` | LRCLIB client, local `.lrc` lookup, manual lyric search + saved overrides, LRC parser, caches |
| `hotkeys.py` | Global hotkeys + transient hotkeys (tap-to-sync) |
| `settings.py` | Settings (schema v3) and data paths (`lyrics-cache`, `lyrics`, `lyric-overrides`, `artwork`, `translations`, `looks`, `models`, `pictures`) |
| `version.py` | App version (`1.4.0`) and GitHub release endpoints |
| `presets.py` | Shareable look codes (`SLO1-…`) and `.slo` files |
| `artwork.py` | Dominant accent colour extraction from album art |
| `translate.py` | MyMemory translation client + disk cache |
| `updater.py` | GitHub release check + hosted-installer launch |
| `audio_reactive.py` | Optional WASAPI loopback audio-reactive meter |
| `music.py` | Free music search (Audius/Deezer/iTunes), local library scan, `MusicPlayer` (QtMultimedia) |
| `call_captions.py` | Local call-audio capture, voice clustering, faster-whisper transcription, echo filtering, Discord name lookup |
| `captions_ui.py` | Call captions window (status, model/mic, speaker renames, recent captions) |
| `prefs.py` | Live Preview Preferences dialog |
| `search_ui.py` | Search & Play dialog (sources, results, player controls, queue) |
| `tests/` | Offline pytest suite (`python -m pytest tests`) |
| `.github/workflows/ci.yml` | GitHub Actions CI on `windows-latest` |
| `assets/meadow.png` | Bundled picture-background image (procedural meadow) |
| `make_meadow.py` | Regenerates `assets/meadow.png` |
| `install.ps1` | One-command terminal installer (Python + `.venv` + packages + shortcuts + silent launch) |
| `uninstall.ps1` | Terminal uninstaller; `-Purge` also removes data, `.venv` and the folder |
| `package.ps1` | Builds `dist\spotify-lyrics-overlay.zip` + `dist\install-online.ps1` (from `install-online.template.ps1`, with the zip's SHA-256 baked in) and prints the shareable one-line install command |
| `install-online.template.ps1` | Hosted one-line installer source: animated loading screen, download + SHA-256 verify, unpack, copy, progress-streamed `install.ps1` run |
| `LICENSE` | MIT license |
| `launch.vbs` | Silent launcher (no console) |
| `run-debug.bat` | Double-clickable launcher with a visible console + log |
| `diagnose.py` / `diagnose.bat` | Writes `diagnose.txt` (syntax, imports, SMTC session, window state, logs) |
| `make_icon.py` | Regenerates `app.ico` |
| `build-exe.ps1` | PyInstaller build script |
| `requirements.txt` | Core Python dependencies (Qt + Multimedia, requests, numpy, mutagen, winrt) |
| `requirements-voice.txt` | Optional call captions + audio-reactive extras (faster-whisper, soundcard, uiautomation) |

## License

MIT — see [LICENSE](LICENSE).
