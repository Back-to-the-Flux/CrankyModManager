"""What happens when Windows hands us a Nexus "Mod Manager Download" link (nxm://...).
It shows no window of its own.

  * Dragon's Dogma 2 links: handed to the manager window through a small queue file
    (data/nxm-queue). The window downloads and installs on the mod's row, with progress.
    If the window isn't open, it's started.
  * Any other game: passed, unchanged, to the program registered before (Vortex).

Started as  "Cranky ModManager.exe" "nxm://..."  or, from source,  nxm_handler.pyw "nxm://...".
"""
import subprocess
import sys
import time
from pathlib import Path

from . import config, nxm, ops

TITLE = "Cranky ModManager"


def is_link(arg) -> bool:
    return str(arg or "").lower().startswith("nxm:")


def main(url):
    cfg = config.load()
    data = cfg["data_dir"]
    try:
        link = nxm.parse(url)
    except nxm.NxmError as e:
        return _error(str(e))

    if link.game != cfg["nexus_game"]:
        try:
            nxm.forward(nxm.previous(data), url)
            ops._log_line(data, f"Passed a {link.game} link (mod {link.mod_id}) to the previous handler")
        except Exception as e:  # noqa: BLE001
            _error(f"This link is for {link.game}, and it couldn't be passed on.\n\n{e}")
        return

    try:
        nxm.enqueue(data, url)
    except OSError as e:
        return _error(f"Couldn't hand the download to Cranky ModManager.\n\n{e}")
    if not nxm.gui_running(data):
        launch_window()
        time.sleep(0.2)


def launch_window():
    """Start the manager window as its own process."""
    if config.FROZEN:
        cmd = [sys.executable]
    else:
        pyw = Path(sys.executable).with_name("pythonw.exe")
        cmd = [str(pyw if pyw.exists() else sys.executable), str(config.ROOT / "Cranky ModManager.pyw")]
    subprocess.Popen(cmd, cwd=str(config.ROOT), close_fds=True)


def _error(msg):
    import tkinter as tk
    from tkinter import messagebox
    r = tk.Tk()
    r.withdraw()
    messagebox.showerror(TITLE, msg, parent=r)
    r.destroy()
