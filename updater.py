"""GitHub release update check + one-click updater launcher."""

from __future__ import annotations

import base64
import re
import subprocess
import sys
from dataclasses import dataclass

import requests

from version import APP_VERSION, INSTALLER_URL, LATEST_RELEASE_API, RELEASES_PAGE, USER_AGENT


@dataclass(frozen=True)
class UpdateInfo:
    version: str
    tag: str
    url: str
    notes: str
    installer_url: str
    published_at: str = ""

    @property
    def display(self) -> str:
        return f"v{self.version}"


class UpdateError(RuntimeError):
    """The update check could not be completed (offline, rate-limited...)."""


def parse_version(value: str) -> tuple[int, int, int]:
    text = str(value or "").strip().lower().lstrip("v")
    match = re.match(r"(\d+)(?:\.(\d+))?(?:\.(\d+))?", text)
    if not match:
        return (0, 0, 0)
    return tuple(int(part or 0) for part in match.groups())  # type: ignore[return-value]


def is_newer(latest: str, current: str = APP_VERSION) -> bool:
    return parse_version(latest) > parse_version(current)


def check_for_update(current: str = APP_VERSION, timeout: float = 8.0) -> UpdateInfo | None:
    """Return the newest release when it is newer than ``current``.

    Returns None when the app is already up to date. Raises UpdateError when
    GitHub cannot be reached or answers with something unexpected.
    """
    try:
        response = requests.get(
            LATEST_RELEASE_API,
            headers={"User-Agent": USER_AGENT, "Accept": "application/vnd.github+json"},
            timeout=timeout,
        )
    except requests.RequestException as exc:
        raise UpdateError(f"Could not reach GitHub: {exc}") from exc
    if response.status_code == 404:
        raise UpdateError("No published release was found on GitHub.")
    if response.status_code == 403:
        raise UpdateError("GitHub rate-limited the update check; try again in a few minutes.")
    if not response.ok:
        raise UpdateError(f"GitHub answered with HTTP {response.status_code}.")
    try:
        data = response.json()
    except ValueError as exc:
        raise UpdateError("GitHub returned an unreadable response.") from exc
    if not isinstance(data, dict):
        raise UpdateError("GitHub returned an unexpected response.")
    tag = str(data.get("tag_name") or "").strip()
    if not tag:
        raise UpdateError("The latest release has no version tag.")
    version = ".".join(str(part) for part in parse_version(tag))
    if not is_newer(tag, current):
        return None
    installer_url = INSTALLER_URL
    for asset in data.get("assets") or []:
        if isinstance(asset, dict) and asset.get("name") == "install-online.ps1":
            url = str(asset.get("browser_download_url") or "")
            if url.startswith("https://"):
                installer_url = url
            break
    return UpdateInfo(
        version=version or tag.lstrip("vV"),
        tag=tag,
        url=str(data.get("html_url") or RELEASES_PAGE),
        notes=str(data.get("body") or ""),
        installer_url=installer_url,
        published_at=str(data.get("published_at") or ""),
    )


def update_command(installer_url: str = INSTALLER_URL) -> str:
    """The PowerShell script the updater console runs."""
    safe_url = installer_url.replace("'", "''")
    return (
        "$ErrorActionPreference = 'Stop'; "
        f"try {{ irm '{safe_url}' | iex }} "
        "catch { Write-Host ''; Write-Host ('Update failed: ' + $_.Exception.Message) "
        "-ForegroundColor Red; Read-Host 'Press Enter to close' }"
    )


def launch_update(installer_url: str = INSTALLER_URL) -> bool:
    """Open a new console that runs the hosted one-line installer/updater.

    The updater downloads the latest release, keeps user settings/cache and
    restarts the overlay. Returns False when a console could not be started.
    """
    script = update_command(installer_url)
    encoded = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
    args = [
        "powershell.exe",
        "-NoProfile",
        "-ExecutionPolicy",
        "Bypass",
        "-EncodedCommand",
        encoded,
    ]
    try:
        kwargs: dict = {}
        if sys.platform == "win32":
            kwargs["creationflags"] = getattr(subprocess, "CREATE_NEW_CONSOLE", 0x00000010)
        subprocess.Popen(args, close_fds=True, **kwargs)
        return True
    except OSError:
        return False
