"""Cranky ModManager updating itself from its GitHub releases (Back-to-the-Flux/CrankyModManager).

A release has one asset, CrankyModManager-<version>.zip, holding the "Cranky ModManager" folder
(exe + _internal + README + install.ps1). To update:
  1. the zip is downloaded to data/downloads and unpacked to data/update/<version>;
  2. the NEW exe is started from there with  --finish-update <folder> <pid>, and the window closes;
  3. the new exe waits for the old one to end, copies itself (exe + _internal) over the old copy
     (keeping the old files until the copy succeeds), starts it, and exits.
No scripts and nothing hidden: a hidden PowerShell doing this looked like malware to antivirus.
data/ and config.json are never touched. Running from source, it only tells you what's new.
"""
import ctypes
import datetime as dt
import shutil
import subprocess
import sys
import time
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




FINISH_ARG = "--finish-update"
EXTRA = ("README.md", "install.ps1")


def start_swap(app_dir: Path, data_dir: Path, pid: int):
    """Start the downloaded exe in finish mode; it takes over once process `pid` has exited."""
    subprocess.Popen([str(app_dir / config.EXE_NAME), FINISH_ARG, str(config.ROOT), str(pid)],
                     cwd=str(app_dir), close_fds=True)


def _wait_for_exit(pid: int, timeout=60):
    SYNCHRONIZE = 0x00100000
    h = ctypes.windll.kernel32.OpenProcess(SYNCHRONIZE, False, pid)
    if not h:
        return                                         # already gone
    try:
        ctypes.windll.kernel32.WaitForSingleObject(h, int(timeout * 1000))
    finally:
        ctypes.windll.kernel32.CloseHandle(h)


def _retry(fn, tries=20, pause=0.5):
    for i in range(tries):
        try:
            return fn()
        except OSError:
            if i == tries - 1:
                raise
            time.sleep(pause)


def finish(src: Path, dest: Path, pid: int, relaunch=True):
    """Run by the NEW exe: replace the copy in `dest` with the files in `src`, then start it.
    Returns True if the new version is in place."""
    log = dest / "data" / "update" / "update.log"
    log.parent.mkdir(parents=True, exist_ok=True)

    def say(text):
        with open(log, "a", encoding="utf-8") as f:
            f.write(f"{dt.datetime.now().isoformat(timespec='seconds')}  {text}\n")

    say(f"Waiting for the old version (pid {pid}) to close")
    _wait_for_exit(pid)
    time.sleep(0.5)
    exe, internal = dest / config.EXE_NAME, dest / "_internal"
    exe_old, internal_old = dest / (config.EXE_NAME + ".old"), dest / "_internal.old"
    for p in (exe_old, internal_old):
        shutil.rmtree(p, ignore_errors=True) if p.is_dir() else p.unlink(missing_ok=True)
    ok = moved_exe = moved_int = False
    try:
        if exe.exists():
            _retry(lambda: exe.rename(exe_old))
            moved_exe = True
        if internal.exists():
            _retry(lambda: internal.rename(internal_old))
            moved_int = True
        shutil.copytree(src / "_internal", internal)
        shutil.copy2(src / config.EXE_NAME, exe)
        for f in EXTRA:
            if (src / f).exists():
                shutil.copy2(src / f, dest / f)
        ok = True
        say("Updated")
    except OSError as e:
        say(f"Update failed, putting the old version back: {e}")
        if moved_int:                      # only undo what was moved; never touch the original
            shutil.rmtree(internal, ignore_errors=True)
            internal_old.rename(internal)
        if moved_exe:
            exe.unlink(missing_ok=True)
            exe_old.rename(exe)
    if relaunch and exe.exists():
        subprocess.Popen([str(exe)], cwd=str(dest), close_fds=True)
    return ok


def finish_from_args(argv):
    """Entry point: Cranky ModManager.exe --finish-update <folder> <pid>."""
    dest, pid = Path(argv[argv.index(FINISH_ARG) + 1]), int(argv[argv.index(FINISH_ARG) + 2])
    finish(Path(sys.executable).resolve().parent, dest, pid)


def cleanup(data_dir: Path):
    """Leftovers of a finished update (called when the window opens): the old exe and _internal,
    and the unpacked update (its exe has exited by now)."""
    for p in (config.ROOT / f"{config.EXE_NAME}.old", config.ROOT / "_internal.old"):
        try:
            shutil.rmtree(p) if p.is_dir() else p.unlink(missing_ok=True)
        except OSError:
            pass
    upd = data_dir / "update"
    if upd.is_dir():
        for p in upd.iterdir():
            if p.is_dir():
                shutil.rmtree(p, ignore_errors=True)
            elif p.name == "apply.ps1":
                p.unlink(missing_ok=True)
