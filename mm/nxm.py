"""Nexus "Mod Manager Download" links (nxm://).

Nexus hands Windows a link like
    nxm://dragonsdogma2/mods/1196/files/13524?key=...&expires=...&user_id=...
and Windows starts whichever program is registered for nxm (HKCU\\Software\\Classes\\nxm).
When Cranky ModManager is registered:
  * Dragon's Dogma 2 links are downloaded through the Nexus API (your saved API key plus the
    link's one-time key/expires, which is what lets a free account download) into
    ModManager/data/downloads, where the manager picks them up.
  * Every other game's link is passed, unchanged, to the program that was registered before
    (Vortex), so nothing changes for other games.

The previous registration is saved in data/nxm-previous.json (and as a .reg export) before
anything is changed; `manage.py nxm off` puts it back.
"""
import ctypes
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import winreg
from dataclasses import dataclass
from pathlib import Path

from . import config, nexus

CLASSES = r"Software\Classes"
MAX_DOWNLOAD = 2 << 30          # 2 GB cap


class NxmError(Exception):
    pass


@dataclass
class Link:
    url: str
    game: str
    mod_id: int
    file_id: int
    key: str
    expires: str


def parse(url: str) -> Link:
    u = urllib.parse.urlparse(url.strip())
    if u.scheme.lower() != "nxm":
        raise NxmError(f"not an nxm link: {url}")
    parts = [p for p in u.path.split("/") if p]
    # nxm://<game>/mods/<id>/files/<file id>
    if len(parts) < 4 or parts[0] != "mods" or parts[2] != "files":
        raise NxmError(f"unrecognised nxm link: {url}")
    q = urllib.parse.parse_qs(u.query)
    return Link(url, u.netloc.lower(), int(parts[1]), int(parts[3]),
                q.get("key", [""])[0], q.get("expires", [""])[0])


# ---------- registration ----------

def _cmd_key(root):
    return f"{root}\\nxm\\shell\\open\\command"


def read_command(root=CLASSES):
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _cmd_key(root)) as k:
            return winreg.QueryValueEx(k, "")[0]
    except OSError:
        return None


def our_command(handler: Path = None):
    """The exe takes links itself; from source, pythonw runs nxm_handler.pyw."""
    if config.FROZEN:
        return f'"{sys.executable}" "%1"'
    handler = handler or config.ROOT / "nxm_handler.pyw"
    pyw = Path(sys.executable).with_name("pythonw.exe")
    if not pyw.exists():
        pyw = Path(sys.executable)
    return f'"{pyw}" "{handler}" "%1"'


def is_ours(cmd: str):
    c = (cmd or "").lower()
    return "nxm_handler.pyw" in c or config.EXE_NAME.lower() in c


def register(handler: Path, data_dir: Path, root=CLASSES):
    """Make Cranky ModManager the nxm handler (per user), remembering the previous one."""
    prev = read_command(root)
    if prev and not is_ours(prev):
        data_dir.mkdir(parents=True, exist_ok=True)
        (data_dir / "nxm-previous.json").write_text(json.dumps({"command": prev}, indent=1), encoding="utf-8")
        if root == CLASSES:
            subprocess.run(["reg", "export", r"HKCU\Software\Classes\nxm",
                            str(data_dir / "nxm-previous.reg"), "/y"],
                           capture_output=True, creationflags=0x08000000)
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, f"{root}\\nxm") as k:
        winreg.SetValueEx(k, "", 0, winreg.REG_SZ, "URL:nxm")
        winreg.SetValueEx(k, "URL Protocol", 0, winreg.REG_SZ, "")
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, _cmd_key(root)) as k:
        winreg.SetValueEx(k, "", 0, winreg.REG_SZ, our_command(handler))
    _notify_shell()


def unregister(data_dir: Path, root=CLASSES):
    """Put the previous handler (Vortex) back. Returns its command, or None if there was none."""
    prev = previous(data_dir)
    if prev:
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, _cmd_key(root)) as k:
            winreg.SetValueEx(k, "", 0, winreg.REG_SZ, prev)
    else:
        for sub in ("nxm\\shell\\open\\command", "nxm\\shell\\open", "nxm\\shell", "nxm"):
            try:
                winreg.DeleteKey(winreg.HKEY_CURRENT_USER, f"{root}\\{sub}")
            except OSError:
                pass
    _notify_shell()
    return prev


def previous(data_dir: Path):
    f = data_dir / "nxm-previous.json"
    if f.exists():
        return json.loads(f.read_text(encoding="utf-8")).get("command")
    return None


def _notify_shell():
    try:
        ctypes.windll.shell32.SHChangeNotify(0x08000000, 0, None, None)   # SHCNE_ASSOCCHANGED
    except Exception:  # noqa: BLE001
        pass


# ---------- forwarding ----------

def forward_command(prev_cmd: str, url: str) -> str:
    """The previous handler's command line with the link filled in."""
    if "%1" in prev_cmd:
        return prev_cmd.replace("%1", url)
    return f'{prev_cmd} "{url}"'


def forward(prev_cmd: str, url: str):
    if not prev_cmd or is_ours(prev_cmd):
        raise NxmError("No other program to pass this link to (Vortex isn't registered anymore).")
    subprocess.Popen(forward_command(prev_cmd, url), close_fds=True)


# ---------- downloading a DD2 link ----------

def _api(client: nexus.Client, path: str):
    req = urllib.request.Request(f"https://api.nexusmods.com/v1{path}", headers=client.headers)
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        if e.code in (401, 403):
            raise NxmError("Nexus refused the download. The link may have expired (they last a few "
                           "minutes); click Mod Manager Download again.") from e
        raise NxmError(f"Nexus answered HTTP {e.code}") from e
    except urllib.error.URLError as e:
        raise NxmError(f"Can't reach Nexus: {e.reason}") from e


def download(link: Link, dest_dir: Path, progress=None) -> Path:
    client = nexus.Client(link.game)
    info = _api(client, f"/games/{link.game}/mods/{link.mod_id}/files/{link.file_id}.json")
    name = Path(info.get("file_name") or f"{link.mod_id}-{link.file_id}.zip").name
    q = urllib.parse.urlencode({"key": link.key, "expires": link.expires})
    cdns = _api(client, f"/games/{link.game}/mods/{link.mod_id}/files/{link.file_id}/download_link.json?{q}")
    if not cdns:
        raise NxmError("Nexus gave no download address")
    dest_dir.mkdir(parents=True, exist_ok=True)
    out = dest_dir / name
    part = out.with_name(out.name + ".part")
    total = int(info.get("size_in_bytes") or 0)
    req = urllib.request.Request(cdns[0]["URI"], headers={"User-Agent": "CrankyModManager/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r, open(part, "wb") as w:
            total = int(r.headers.get("Content-Length") or total)
            done = 0
            while True:
                chunk = r.read(1 << 16)
                if not chunk:
                    break
                done += len(chunk)
                if done > MAX_DOWNLOAD:
                    raise NxmError("download is larger than expected; stopped")
                w.write(chunk)
                if progress:
                    progress(done, total)
        if total and part.stat().st_size != total:
            raise NxmError("download was incomplete; click Mod Manager Download again")
        os.replace(part, out)
    except Exception:
        part.unlink(missing_ok=True)
        raise
    return out


# ---------- handing links to the manager ----------

def queue_dir(data_dir: Path) -> Path:
    return data_dir / "nxm-queue"


def enqueue(data_dir: Path, url: str) -> Path:
    """Leave a link for the manager to download (atomic: written then renamed)."""
    q = queue_dir(data_dir)
    q.mkdir(parents=True, exist_ok=True)
    # Windows' clock ticks coarsely: two links in one tick must not share a name.
    t, n = time.time_ns(), 0
    while (q / f"{t:020d}-{n:03d}.url").exists() or (q / f"{t:020d}-{n:03d}.url.tmp").exists():
        n += 1
    name = f"{t:020d}-{n:03d}.url"
    tmp = q / (name + ".tmp")
    tmp.write_text(url, encoding="utf-8")
    os.replace(tmp, q / name)
    return q / name


def dequeue(data_dir: Path):
    """Waiting links, oldest first; each is removed as it's handed out."""
    q = queue_dir(data_dir)
    if not q.exists():
        return []
    out = []
    for f in sorted(q.glob("*.url")):
        try:
            out.append(f.read_text(encoding="utf-8").strip())
            f.unlink()
        except OSError:
            pass
    return out


# ---------- is the manager window open? ----------

def write_lock(data_dir: Path):
    data_dir.mkdir(parents=True, exist_ok=True)
    (data_dir / "gui.lock").write_text(str(os.getpid()), encoding="ascii")


def clear_lock(data_dir: Path):
    try:
        f = data_dir / "gui.lock"
        if f.read_text(encoding="ascii").strip() == str(os.getpid()):
            f.unlink()
    except OSError:
        pass


def gui_running(data_dir: Path) -> bool:
    try:
        pid = int((data_dir / "gui.lock").read_text(encoding="ascii").strip())
    except (OSError, ValueError):
        return False
    h = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid)       # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return False
    code = ctypes.c_ulong()
    ctypes.windll.kernel32.GetExitCodeProcess(h, ctypes.byref(code))
    ctypes.windll.kernel32.CloseHandle(h)
    return code.value == 259                                         # STILL_ACTIVE
