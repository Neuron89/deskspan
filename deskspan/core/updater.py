"""Updates from the project's GitHub releases. No UI imports.

check() asks GitHub for the latest release and says whether it is newer than this copy.
download() fetches the file for this platform and checks its SHA-256 against the one
GitHub publishes. On Windows, install() swaps the downloaded exe in for the running one
(a running exe can be renamed but not overwritten) and starts it; the new copy waits for
this one to exit, then removes the old file. Elsewhere, or when running from source, the
caller opens the release page instead.
"""
import hashlib
import json
import os
import platform
import re
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass

from .. import APP_NAME, __version__
from . import paths

REPO = "Neuron89/deskspan"
API_LATEST = "https://api.github.com/repos/%s/releases/latest" % REPO
RELEASES_PAGE = "https://github.com/%s/releases/latest" % REPO
USER_AGENT = "%s/%s (update check)" % (APP_NAME, __version__)
TIMEOUT = 20
CHECK_EVERY_HOURS = 24          # the app's automatic check; the button always asks
_ALLOWED_HOSTS = ("github.com", "api.github.com", "objects.githubusercontent.com",
                  "release-assets.githubusercontent.com")


class UpdateError(Exception):
    """Something went wrong checking or installing; str() is fit to show to the user."""


@dataclass
class Release:
    version: str
    notes: str
    page_url: str
    asset_name: str = ""
    asset_url: str = ""
    size: int = 0
    sha256: str = ""


def parse_version(text):
    """'v0.2.10' -> (0, 2, 10). Anything after the numbers (e.g. '-beta') is ignored."""
    m = re.match(r"\s*v?(\d+(?:\.\d+)*)", str(text or ""))
    if not m:
        return ()
    nums = [int(n) for n in m.group(1).split(".")]
    while len(nums) > 1 and nums[-1] == 0:
        nums.pop()
    return tuple(nums)


def is_newer(candidate, current=__version__):
    return parse_version(candidate) > parse_version(current)


def asset_name_for_platform(system=None, machine=None):
    system = system or sys.platform
    if system == "win32":
        return "DeskSpan.exe"
    if system == "darwin":
        machine = (machine or platform.machine()).lower()
        return "DeskSpan-macOS-apple-silicon.zip" if machine in ("arm64", "aarch64") else "DeskSpan-macOS-intel.zip"
    return ""


def can_self_install():
    """True when this is the packaged Windows exe, which can replace itself."""
    return sys.platform == "win32" and bool(getattr(sys, "frozen", False))


def _host_ok(url):
    host = urllib.parse.urlparse(url).hostname or ""
    return url.startswith("https://") and host in _ALLOWED_HOSTS


def _open(url, accept="application/vnd.github+json"):
    if not _host_ok(url):
        raise UpdateError("Refusing to download from an unexpected address: %s" % url)
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": accept})
    try:
        return urllib.request.urlopen(req, timeout=TIMEOUT)
    except urllib.error.HTTPError as e:
        if e.code == 403:
            raise UpdateError("GitHub is limiting requests right now; try again in a while.")
        if e.code == 404:
            raise UpdateError("No published release was found.")
        raise UpdateError("GitHub answered %s." % e.code)
    except (urllib.error.URLError, OSError) as e:
        raise UpdateError("Could not reach GitHub - are you online? (%s)" % getattr(e, "reason", e))


def latest_release():
    with _open(API_LATEST) as resp:
        try:
            data = json.loads(resp.read().decode("utf-8"))
        except ValueError:
            raise UpdateError("GitHub sent an answer DeskSpan could not read.")
    rel = Release(version=str(data.get("tag_name", "")).lstrip("v"), notes=data.get("body") or "",
                  page_url=data.get("html_url") or RELEASES_PAGE)
    wanted = asset_name_for_platform()
    for a in data.get("assets") or []:
        if a.get("name") == wanted:
            rel.asset_name = wanted
            rel.asset_url = a.get("browser_download_url", "")
            rel.size = int(a.get("size") or 0)
            digest = a.get("digest") or ""
            if digest.startswith("sha256:"):
                rel.sha256 = digest.split(":", 1)[1].lower()
    return rel


def update_dir():
    return paths.sub_dir("update")


def download(rel, progress=None):
    """Download rel's file into the update folder and check it. Returns the file path."""
    if not rel.asset_url:
        raise UpdateError("This release has no download for this computer yet - it may still be building. "
                          "Try again in a few minutes.")
    dest = os.path.join(update_dir(), "%s-%s%s" % (APP_NAME, rel.version, os.path.splitext(rel.asset_name)[1]))
    part = dest + ".part"
    h = hashlib.sha256()
    done = 0
    with _open(rel.asset_url, accept="application/octet-stream") as resp, open(part, "wb") as f:
        total = rel.size or int(resp.headers.get("Content-Length") or 0)
        while True:
            chunk = resp.read(256 * 1024)
            if not chunk:
                break
            f.write(chunk)
            h.update(chunk)
            done += len(chunk)
            if progress:
                progress(done, total)
    if rel.size and done != rel.size:
        os.remove(part)
        raise UpdateError("The download was cut short (%d of %d bytes). Try again." % (done, rel.size))
    if rel.sha256 and h.hexdigest() != rel.sha256:
        os.remove(part)
        raise UpdateError("The downloaded file did not match its published checksum, so it was not installed.")
    os.replace(part, dest)
    return dest


def install(new_file, exe=None):
    """Windows, packaged: put new_file where the running exe is and start it.

    The caller must quit straight after this returns. The new copy is started with
    --after-update PID so it waits for this process to end before it opens."""
    if not can_self_install():
        raise UpdateError("Automatic install only works in the packaged Windows app.")
    exe = exe or sys.executable
    old = exe + ".old"
    try:
        if os.path.exists(old):
            os.remove(old)
    except OSError:
        old = exe + ".%d.old" % int(time.time())
    try:
        os.replace(exe, old)                      # a running exe may be renamed
    except OSError as e:
        raise UpdateError("Could not move the running DeskSpan aside: %s" % e)
    try:
        os.replace(new_file, exe)
    except OSError as e:
        os.replace(old, exe)                      # put things back
        raise UpdateError("Could not put the new DeskSpan in place: %s" % e)
    flags = 0x00000008 | 0x00000200               # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
    # Without this, the new exe inherits PyInstaller's variables from this process and runs from
    # this copy's temporary folder, which is deleted as this copy exits ("No module named ...").
    env = dict(os.environ, PYINSTALLER_RESET_ENVIRONMENT="1")
    subprocess.Popen([exe, "--after-update", str(os.getpid())], close_fds=True, creationflags=flags,
                     cwd=os.path.dirname(exe), env=env)


def wait_for_exit(pid, timeout=30):
    """Block until process pid has ended (or timeout seconds pass)."""
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return
    if sys.platform == "win32":
        import ctypes
        SYNCHRONIZE = 0x00100000
        k32 = ctypes.windll.kernel32
        handle = k32.OpenProcess(SYNCHRONIZE, False, pid)
        if handle:
            k32.WaitForSingleObject(handle, int(timeout * 1000))
            k32.CloseHandle(handle)
        return
    end = time.time() + timeout
    while time.time() < end:
        try:
            os.kill(pid, 0)
        except OSError:
            return
        time.sleep(0.2)


def clean_after_update(exe=None):
    """Remove the previous exe and old downloads left by an earlier update. Never raises."""
    exe = exe or sys.executable
    folder = os.path.dirname(exe)
    base = os.path.basename(exe)
    for _ in range(10):                           # the old copy may take a moment to let go of its file
        left = [n for n in os.listdir(folder) if n.startswith(base + ".") and n.endswith(".old")]
        for n in list(left):
            try:
                os.remove(os.path.join(folder, n))
                left.remove(n)
            except OSError:
                pass
        if not left:
            break
        time.sleep(0.5)
    try:
        for n in os.listdir(update_dir()):
            try:
                os.remove(os.path.join(update_dir(), n))
            except OSError:
                pass
    except OSError:
        pass
