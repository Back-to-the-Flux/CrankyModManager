"""Cranky ModManager updating itself from its GitHub releases (Back-to-the-Flux/CrankyModManager).

A release has one asset, CrankyModManager-<version>.zip, holding the "Cranky ModManager" folder
(exe + _internal + README + install.ps1). To update:
  1. the zip is downloaded to data/downloads and unpacked to data/update/<version>;
  2. a small PowerShell script (data/update/apply.ps1) is started, hidden, and the window closes;
  3. the script waits for the old process to end, swaps in the new exe and _internal (keeping the
     old ones until the copy succeeds), and starts the new version.
data/ and config.json are never touched. Running from source, it only tells you what's new.
"""
import shutil
import subprocess
import zipfile
from pathlib import Path

from . import __version__, config, github
from .nexus import version_key

REPO = "Back-to-the-Flux/CrankyModManager"
ASSET = "CrankyModManager-*.zip"
TOP = "Cranky ModManager"


def check():
    """The newest release if it's newer than this copy, else None. Adds 'whats_new'."""
    rels = github.releases(REPO, 20)
    rel = github.latest_release(REPO, ASSET, rels)
    if version_key(rel["number"]) <= version_key(__version__):
        return None
    rel["whats_new"] = github.release_notes(__version__, rel["number"], rels)
    return rel


def can_install() -> bool:
    return config.FROZEN


def download(rel, data_dir: Path, progress=None) -> Path:
    """Fetch and unpack the release. Returns the folder holding the new exe and _internal."""
    mod = {"source": {"type": "github", "repo": REPO, "asset": ASSET}}
    z = github.download(rel, mod, data_dir / "downloads", progress)
    out = data_dir / "update" / rel["number"]
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir(parents=True)
    with zipfile.ZipFile(z) as zf:
        for n in zf.namelist():
            p = (out / n).resolve()
            if out.resolve() not in p.parents and p != out.resolve():
                raise github.GitHubError(f"unsafe path in the update zip: {n}")
        zf.extractall(out)
    app = out / TOP
    if not (app / config.EXE_NAME).is_file() or not (app / "_internal").is_dir():
        raise github.GitHubError("the update zip doesn't hold Cranky ModManager.exe and _internal")
    z.unlink(missing_ok=True)
    return app


SCRIPT = r'''param([int]$WaitPid, [string]$Src, [string]$Dest, [string]$Log)
$ErrorActionPreference = "Stop"
function Say($t) { Add-Content -Path $Log -Value ("{0:s}  {1}" -f (Get-Date), $t) }
try {
    Say "Waiting for Cranky ModManager (pid $WaitPid) to close"
    try { Wait-Process -Id $WaitPid -Timeout 60 -ErrorAction Stop } catch { }
    Start-Sleep -Milliseconds 500
    $exe = Join-Path $Dest "Cranky ModManager.exe"
    $int = Join-Path $Dest "_internal"
    Remove-Item "$exe.old", "$int.old" -Recurse -Force -ErrorAction SilentlyContinue
    for ($i = 0; $i -lt 20; $i++) {
        try { Rename-Item $exe "Cranky ModManager.exe.old"; break } catch { Start-Sleep -Milliseconds 500 }
    }
    if (Test-Path $int) { Rename-Item $int "_internal.old" }
    try {
        Copy-Item (Join-Path $Src "_internal") $int -Recurse
        Copy-Item (Join-Path $Src "Cranky ModManager.exe") $exe
        foreach ($f in "README.md", "install.ps1") {
            if (Test-Path (Join-Path $Src $f)) { Copy-Item (Join-Path $Src $f) (Join-Path $Dest $f) -Force }
        }
        Say "Updated"
    } catch {
        Say "Copy failed, putting the old version back: $_"
        Remove-Item $int -Recurse -Force -ErrorAction SilentlyContinue
        Remove-Item $exe -Force -ErrorAction SilentlyContinue
        Rename-Item "$int.old" "_internal"
        Rename-Item "$exe.old" "Cranky ModManager.exe"
    }
    Start-Process -FilePath $exe -WorkingDirectory $Dest
    Remove-Item "$exe.old", "$int.old" -Recurse -Force -ErrorAction SilentlyContinue
    Remove-Item (Split-Path $Src) -Recurse -Force -ErrorAction SilentlyContinue
} catch { Say "Update failed: $_" }
'''


def start_swap(app_dir: Path, data_dir: Path, pid: int):
    """Start the hidden helper that replaces this copy once process `pid` has exited."""
    upd = data_dir / "update"
    upd.mkdir(parents=True, exist_ok=True)
    script = upd / "apply.ps1"
    script.write_text(SCRIPT, encoding="utf-8")
    subprocess.Popen(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-WindowStyle", "Hidden",
         "-File", str(script), "-WaitPid", str(pid), "-Src", str(app_dir),
         "-Dest", str(config.ROOT), "-Log", str(upd / "update.log")],
        # Hidden, in its own process group so it outlives this window. Not DETACHED_PROCESS:
        # PowerShell without a console quits at once.
        creationflags=0x08000000 | 0x00000200,
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        close_fds=True, cwd=str(upd))


def cleanup(data_dir: Path):
    """Leftovers of a finished update (called at start)."""
    for p in (config.ROOT / f"{config.EXE_NAME}.old", config.ROOT / "_internal.old"):
        try:
            shutil.rmtree(p) if p.is_dir() else p.unlink(missing_ok=True)
        except OSError:
            pass
