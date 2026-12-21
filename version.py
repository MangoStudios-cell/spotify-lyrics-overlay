"""Single source of truth for the app version and release endpoints."""

from __future__ import annotations

APP_VERSION = "1.3.0"
GITHUB_REPO = "MangoStudios-cell/spotify-lyrics-overlay"
RELEASES_PAGE = f"https://github.com/{GITHUB_REPO}/releases/latest"
LATEST_RELEASE_API = f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest"
INSTALLER_URL = (
    f"https://github.com/{GITHUB_REPO}/releases/latest/download/install-online.ps1"
)
DOWNLOAD_PAGE = f"https://github.com/{GITHUB_REPO}/releases/latest"
USER_AGENT = f"SpotifyLyricsOverlay/{APP_VERSION} (local Windows desktop app)"
