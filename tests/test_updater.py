from __future__ import annotations

import base64

import pytest
import requests

from updater import (
    UpdateError,
    UpdateInfo,
    check_for_update,
    is_newer,
    launch_update,
    parse_version,
    update_command,
)


def test_parse_version_variants():
    assert parse_version("v1.3.0") == (1, 3, 0)
    assert parse_version("1.10.2") == (1, 10, 2)
    assert parse_version("V2.0") == (2, 0, 0)
    assert parse_version("garbage") == (0, 0, 0)
    assert parse_version("") == (0, 0, 0)


def test_is_newer_compares_numerically_not_lexically():
    assert is_newer("v1.10.0", "1.9.9")
    assert is_newer("1.3.0", "1.2.0")
    assert not is_newer("1.2.0", "1.2.0")
    assert not is_newer("1.2.0", "1.3.0")
    assert not is_newer("garbage", "1.0.0")


class _Resp:
    def __init__(self, status=200, payload=None, exc=None):
        self.status_code = status
        self.ok = 200 <= status < 300
        self._payload = payload
        self._exc = exc

    def json(self):
        if self._exc is not None:
            raise self._exc
        return self._payload


def _patch_requests(monkeypatch, resp):
    seen = {}

    def fake_get(url, headers=None, timeout=None):
        seen["url"] = url
        seen["headers"] = headers or {}
        seen["timeout"] = timeout
        if isinstance(resp, Exception):
            raise resp
        return resp

    monkeypatch.setattr("updater.requests.get", fake_get)
    return seen


def test_check_for_update_returns_info_with_installer_asset(monkeypatch):
    monkeypatch.setattr("updater.APP_VERSION", "1.3.0")
    resp = _Resp(
        200,
        {
            "tag_name": "v1.4.0",
            "html_url": "https://github.com/x/y/releases/tag/v1.4.0",
            "body": "Notes",
            "published_at": "2026-12-20T00:00:00Z",
            "assets": [
                {"name": "other.zip", "browser_download_url": "https://example.com/other.zip"},
                {"name": "install-online.ps1", "browser_download_url": "https://example.com/install-online.ps1"},
            ],
        },
    )
    seen = _patch_requests(monkeypatch, resp)
    info = check_for_update("1.3.0")
    assert isinstance(info, UpdateInfo)
    assert info.version == "1.4.0"
    assert info.tag == "v1.4.0"
    assert info.display == "v1.4.0"
    assert info.installer_url == "https://example.com/install-online.ps1"
    assert info.notes == "Notes"
    assert "SpotifyLyricsOverlay" in seen["headers"]["User-Agent"]
    assert seen["timeout"] == 8.0


def test_check_for_update_up_to_date_returns_none(monkeypatch):
    _patch_requests(monkeypatch, _Resp(200, {"tag_name": "v1.3.0"}))
    assert check_for_update("1.3.0") is None


def test_check_for_update_ignores_insecure_asset_url(monkeypatch):
    _patch_requests(
        monkeypatch,
        _Resp(
            200,
            {
                "tag_name": "v9.0.0",
                "assets": [{"name": "install-online.ps1", "browser_download_url": "http://insecure.example/i.ps1"}],
            },
        ),
    )
    info = check_for_update("1.0.0")
    assert info is not None
    assert info.installer_url.startswith("https://github.com/")


@pytest.mark.parametrize(
    "resp, message",
    [
        (requests.ConnectionError("offline"), "Could not reach GitHub"),
        (_Resp(404, {}), "No published release"),
        (_Resp(403, {}), "rate-limited"),
        (_Resp(500, {}), "HTTP 500"),
        (_Resp(200, None, ValueError("bad json")), "unreadable"),
        (_Resp(200, []), "unexpected"),
        (_Resp(200, {"tag_name": ""}), "no version tag"),
    ],
)
def test_check_for_update_errors(monkeypatch, resp, message):
    _patch_requests(monkeypatch, resp)
    with pytest.raises(UpdateError) as info:
        check_for_update("1.0.0")
    assert message in str(info.value)


def test_update_command_quotes_single_quotes():
    cmd = update_command("https://example.com/it's.ps1")
    assert "https://example.com/it''s.ps1" in cmd
    assert "irm '" in cmd
    assert "iex" in cmd


def test_launch_update_spawns_encoded_powershell(monkeypatch):
    captured = {}

    class FakePopen:
        def __init__(self, args, **kwargs):
            captured["args"] = args
            captured["kwargs"] = kwargs

    monkeypatch.setattr("updater.sys.platform", "win32")
    monkeypatch.setattr("updater.subprocess.Popen", FakePopen)
    assert launch_update("https://example.com/install-online.ps1") is True
    args = captured["args"]
    assert args[:3] == ["powershell.exe", "-NoProfile", "-ExecutionPolicy"]
    assert args[3:5] == ["Bypass", "-EncodedCommand"]
    decoded = base64.b64decode(args[5]).decode("utf-16-le")
    assert "https://example.com/install-online.ps1" in decoded
    assert "Update failed" in decoded


def test_launch_update_reports_spawn_failure(monkeypatch):
    def boom(*_a, **_k):
        raise OSError("no powershell")

    monkeypatch.setattr("updater.subprocess.Popen", boom)
    assert launch_update("https://example.com/install-online.ps1") is False
