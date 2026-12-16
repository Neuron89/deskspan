import hashlib
import io
import json
import os
import sys

import pytest

from deskspan.core import updater


def test_versions():
    assert updater.parse_version("v0.2.10") == (0, 2, 10)
    assert updater.parse_version("1.0.0") == updater.parse_version("1")
    assert updater.is_newer("0.2.10", "0.2.9")
    assert updater.is_newer("v0.3.0", "0.2.1")
    assert not updater.is_newer("0.2.1", "0.2.1")
    assert not updater.is_newer("0.2.0", "0.2.1")
    assert not updater.is_newer("garbage", "0.2.1")


def test_asset_names():
    assert updater.asset_name_for_platform("win32") == "DeskSpan.exe"
    assert updater.asset_name_for_platform("darwin", "arm64") == "DeskSpan-macOS-apple-silicon.zip"
    assert updater.asset_name_for_platform("darwin", "x86_64") == "DeskSpan-macOS-intel.zip"


class _Resp(io.BytesIO):
    headers = {}

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()


def _release(payload):
    data = {"tag_name": "v9.9.9", "body": "notes", "html_url": "https://github.com/Neuron89/deskspan/releases/tag/v9.9.9",
            "assets": [{"name": updater.asset_name_for_platform(), "size": len(payload),
                        "browser_download_url": "https://github.com/Neuron89/deskspan/releases/download/v9.9.9/x",
                        "digest": "sha256:" + hashlib.sha256(payload).hexdigest()}]}
    return data


def test_latest_and_download(tmp_path, monkeypatch):
    monkeypatch.setenv("DESKSPAN_DATA_DIR", str(tmp_path))
    payload = os.urandom(300_000)
    calls = []

    def fake_urlopen(req, timeout=None):
        calls.append(req.full_url)
        if req.full_url == updater.API_LATEST:
            return _Resp(json.dumps(_release(payload)).encode())
        return _Resp(payload)
    monkeypatch.setattr(updater.urllib.request, "urlopen", fake_urlopen)
    rel = updater.latest_release()
    assert rel.version == "9.9.9" and updater.is_newer(rel.version)
    seen = []
    path = updater.download(rel, progress=lambda d, t: seen.append((d, t)))
    assert open(path, "rb").read() == payload
    assert seen[-1] == (len(payload), len(payload))

    rel.sha256 = "0" * 64                       # tampered or corrupted download is refused
    with pytest.raises(updater.UpdateError):
        updater.download(rel)
    assert not os.path.exists(path + ".part")


def test_refuses_other_hosts():
    rel = updater.Release("9", "", "", "DeskSpan.exe", "https://evil.example.com/DeskSpan.exe", 1, "")
    with pytest.raises(updater.UpdateError):
        updater.download(rel)


def test_install_swaps_and_cleans(tmp_path, monkeypatch):
    monkeypatch.setenv("DESKSPAN_DATA_DIR", str(tmp_path / "data"))
    exe = tmp_path / "app" / "DeskSpan.exe"
    exe.parent.mkdir()
    exe.write_bytes(b"old")
    new = tmp_path / "new.exe"
    new.write_bytes(b"new")
    started = []
    monkeypatch.setattr(updater, "can_self_install", lambda: True)
    monkeypatch.setattr(updater.subprocess, "Popen", lambda args, **kw: started.append((args, kw)))
    updater.install(str(new), exe=str(exe))
    assert exe.read_bytes() == b"new"
    assert (tmp_path / "app" / "DeskSpan.exe.old").read_bytes() == b"old"
    args, kw = started[0]
    assert args[0] == str(exe) and args[1] == "--after-update"
    assert kw["env"]["PYINSTALLER_RESET_ENVIRONMENT"] == "1"     # else the new exe reuses our temp folder
    updater.clean_after_update(exe=str(exe))
    assert not (tmp_path / "app" / "DeskSpan.exe.old").exists()
    assert exe.exists()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows exe swap")
def test_install_needs_packaged_app():
    with pytest.raises(updater.UpdateError):
        updater.install("x")
