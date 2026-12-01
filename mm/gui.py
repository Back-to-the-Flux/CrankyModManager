"""Cranky ModManager: the window. Start it with "Cranky ModManager.exe" or, from source,
"Cranky ModManager.pyw" (no console).

On a new PC, mm/setup.py runs first (find the game, take over Fluffy's mods or start fresh).
"""
import datetime as dt
import io
import os
import queue
import shutil
import threading
import tkinter as tk
import traceback
import webbrowser
import zipfile
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from . import (__version__, archive, config, devmods, github, known, nexus, nexus_names, nxm, ops,
               selfupdate, state)

APP = "Cranky ModManager"
APP_ROW = "app:cranky"            # the manager's own row (it updates itself from GitHub)
APP_SUMMARY = ("This mod manager. It updates itself from its GitHub releases "
               "(Back-to-the-Flux/CrankyModManager): press Update and it closes, updates and reopens.")
DOWNLOAD_EXTS = (".zip", ".7z", ".rar")
SECTIONS = [("core", "RE Framework"), ("nexus", "Nexus Mods"), ("github", "GitHub Mods"), ("local", "Local Mods"),
            ("dev", "Development")]
CORE_SUMMARY = ("The script and plugin framework every REFramework mod runs on. Updated from the "
                "nightly builds on GitHub (praydog/REFramework-nightly), which are newer than Nexus.")


def is_github(m):
    return (m.get("source") or {}).get("type") == "github"


def progress_bar(frac, width=12):
    frac = max(0.0, min(1.0, frac))
    n = round(frac * width)
    return "█" * n + "░" * (width - n) + f"  {int(frac * 100)}%"

# Dark palette
BG = "#1e1f22"        # window
PANEL = "#2b2d31"     # buttons, tabs, section rows
FIELD = "#232428"     # list and text backgrounds
HEAD = "#313338"      # column headings
BORDER = "#3a3c42"
FG = "#e3e5e8"
MUTED = "#949ba4"
SEL = "#35507a"
BLUE = "#6cb6ff"      # update on Nexus
GREEN = "#57d38c"     # downloaded, ready
ORANGE = "#e8a85a"    # edited by you
RED = "#ff7a7a"       # missing files
UP, DOWN = "▲", "▼"


def simple(s: str) -> str:
    """Letters and digits only, lower case: '0.6.9-markers' == '0-6-9-markers'."""
    return "".join(ch for ch in s.lower() if ch.isalnum())


def apply_dark_theme(root):
    style = ttk.Style(root)
    style.theme_use("clam")
    style.configure(".", background=BG, foreground=FG, fieldbackground=FIELD, bordercolor=BORDER,
                    lightcolor=PANEL, darkcolor=PANEL, troughcolor=BG, focuscolor=SEL,
                    selectbackground=SEL, selectforeground=FG, insertcolor=FG, font=("Segoe UI", 10))
    style.configure("TButton", background=PANEL, foreground=FG, padding=(14, 6), borderwidth=1)
    style.map("TButton",
              background=[("disabled", BG), ("pressed", SEL), ("active", "#3a3d44")],
              foreground=[("disabled", "#5c6068")],
              bordercolor=[("disabled", "#2a2c30")])
    style.configure("Treeview", background=FIELD, fieldbackground=FIELD, foreground=FG,
                    rowheight=27, borderwidth=0)
    style.map("Treeview", background=[("selected", SEL)], foreground=[("selected", FG)])
    style.configure("Treeview.Heading", background=HEAD, foreground=MUTED, relief="flat",
                    font=("Segoe UI", 9, "bold"), padding=(6, 5))
    style.map("Treeview.Heading", background=[("active", "#3a3d44")])
    style.configure("TNotebook", background=BG, borderwidth=0, tabmargins=(0, 4, 0, 0))
    style.configure("TNotebook.Tab", background=PANEL, foreground=MUTED, padding=(14, 5), borderwidth=0)
    style.map("TNotebook.Tab", background=[("selected", FIELD)], foreground=[("selected", FG)])
    style.configure("TScrollbar", background=PANEL, troughcolor=FIELD, arrowcolor=MUTED,
                    bordercolor=FIELD, gripcount=0)
    style.map("TScrollbar", background=[("active", "#3a3d44")])
    style.configure("TEntry", fieldbackground=FIELD, foreground=FG, padding=4)
    style.configure("TCheckbutton", background=BG, foreground=FG, indicatorbackground=FIELD,
                    indicatorforeground=FG, focuscolor=BG)
    style.map("TCheckbutton", background=[("active", BG)], indicatorbackground=[("selected", SEL)])
    style.configure("TRadiobutton", background=BG, foreground=FG, indicatorbackground=FIELD,
                    indicatorforeground=FG, focuscolor=BG)
    style.map("TRadiobutton", background=[("active", BG)], indicatorbackground=[("selected", SEL)])
    style.configure("TPanedwindow", background=BG)
    style.configure("Sash", sashthickness=6, background=BG)
    style.configure("Status.TLabel", background=PANEL, foreground=MUTED, padding=(10, 4))
    style.configure("Card.TFrame", background=FIELD)
    root.configure(background=BG)
    root.option_add("*Menu.background", PANEL)
    root.option_add("*Menu.foreground", FG)
    root.option_add("*Menu.activeBackground", SEL)
    root.option_add("*Menu.activeForeground", FG)
    root.option_add("*Menu.disabledForeground", "#5c6068")
    root.option_add("*Menu.relief", "flat")


def set_icon(root):
    """The gear-and-crank icon on this window and every dialog it opens."""
    try:
        if config.ICON.exists():
            root.iconbitmap(default=str(config.ICON))
    except tk.TclError:
        pass


def dark_title_bar(win):
    """Windows 10/11 dark title bar (ignored elsewhere)."""
    try:
        import ctypes
        win.update_idletasks()
        hwnd = ctypes.windll.user32.GetParent(win.winfo_id())
        val = ctypes.c_int(1)
        for attr in (20, 19):          # DWMWA_USE_IMMERSIVE_DARK_MODE (new, old)
            if ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, attr, ctypes.byref(val), 4) == 0:
                break
    except Exception:  # noqa: BLE001
        pass


def dark_text(widget, **kw):
    widget.configure(background=FIELD, foreground=FG, insertbackground=FG, selectbackground=SEL,
                     selectforeground=FG, borderwidth=0, highlightthickness=0, **kw)
    return widget


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title(f"{APP} {__version__}")
        self.geometry("1320x800")
        self.minsize(980, 520)
        self.cfg = config.load()
        self.mgr = ops.Manager(self.cfg)
        self.problems = {}            # mod_id -> {"edited": [...], "missing": [...]}
        self.busy = False
        self.checking = False
        self.events = queue.Queue()
        self.report_callback_exception = self._on_error
        self.nexus = nexus.load_cache(self.cfg["data_dir"])
        self.downloads = Path(self.cfg.get("downloads_dir") or Path.home() / "Downloads")
        self.ready = {}               # mod_id -> downloaded archive of its update
        self.gh_dir = self.cfg["data_dir"] / "downloads"    # GitHub downloads land here, not in Downloads
        self.fetching = set()         # mod ids whose GitHub download is running
        self.auto_install = set()     # mod ids to install as soon as their download arrives
        self.progress = {}            # mod id -> (phase, 0..1) shown as a bar on its row
        self._downloaded_now = set()  # downloaded in this run: download is 80% of the bar, install 20%
        self._nxm_pending = []        # Nexus links handed over by nxm_handler, waiting to download
        self._gh_queue = []           # GitHub downloads waiting their turn (one download at a time)
        self.app_update = None        # newer Cranky ModManager release, if any
        self.app_checked = False
        self.app_error = ""           # why the last check for a new Cranky failed, if it did
        self.app_progress = None      # 0..1 while its update downloads
        self.nxm_active = False
        self.links = False            # do Nexus Mod Manager Download links come to us?
        self._offered = set()         # new-mod downloads already offered this session
        self._prompting = False
        self._sizes = {}              # download path -> size at last poll (wait until it settles)
        self._meta = {}               # (archive, root) -> modinfo description/author/screenshot
        self._photo = None            # keep the shown image alive
        shutil.rmtree(self.cfg["data_dir"] / "tmp", ignore_errors=True)   # leftovers from cancelled installs

        set_icon(self)
        apply_dark_theme(self)
        self._build()
        dark_title_bar(self)
        nxm.write_lock(self.cfg["data_dir"])          # lets the link handler know we're open
        self.protocol("WM_DELETE_WINDOW", self._close)
        self.refresh()
        self.after(100, self._pump)
        if self.mgr.st is None:
            messagebox.showinfo(APP, "Setup hasn't finished. Close this window and open Cranky ModManager again.")
            return
        self._reclaim_nxm()
        self.after(500, self._poll_downloads)
        self.after(700, self._poll_nxm_queue)
        if self.cfg.get("check_on_launch", True):
            self.after(800, self.check_updates)      # check Nexus/GitHub on launch (Settings)

    def _close(self):
        nxm.clear_lock(self.cfg["data_dir"])
        self.destroy()

    def _reclaim_nxm(self):
        """If Nexus links are switched on but another program (Vortex) took them back, retake them."""
        data = self.cfg["data_dir"]
        if not (data / "nxm-enabled").exists():
            return
        cur = nxm.read_command() or ""
        handler = config.ROOT / "nxm_handler.pyw"
        if not nxm.is_ours(cur):
            try:
                nxm.register(handler, data)
                self.after(2000, lambda: self._set_status(
                    "Nexus Mod Manager Download links were taken back from another program."))
            except OSError:
                pass
        elif cur.lower() != nxm.our_command(handler).lower():
            try:
                nxm.register(handler, data)       # moved, or exe vs source: point links at this copy
            except OSError:
                pass

    # ---------- layout ----------

    def _build(self):
        bar = ttk.Frame(self, padding=(10, 10, 10, 8))
        bar.pack(fill="x")
        self.buttons = {}
        for label, cmd in [("Check updates", self.check_updates), ("Update", self.update_mod),
                           ("Update all", self.update_all), ("Add mod", self.install),
                           ("Enable / Disable", self.toggle),
                           ("Verify", self.refresh), ("Game folder", self.open_game),
                           ("Launch game", self.launch_game), ("Settings", self.open_settings)]:
            b = ttk.Button(bar, text=label, command=cmd)
            b.pack(side="left", padx=(0, 6))
            self.buttons[label] = b
        self.filter_var = tk.StringVar()
        self.filter_var.trace_add("write", lambda *_: self._fill())
        ttk.Entry(bar, textvariable=self.filter_var, width=26).pack(side="right")
        ttk.Label(bar, text="Filter", foreground=MUTED).pack(side="right", padx=(0, 6))

        self.status = ttk.Label(self, anchor="w", style="Status.TLabel")
        self.status.pack(side="bottom", fill="x")

        pane = ttk.PanedWindow(self, orient="horizontal")
        pane.pack(fill="both", expand=True, padx=10, pady=(0, 10))

        # Mod list, grouped into sections.
        left = ttk.Frame(pane)
        cols = ("pos", "on", "name", "version", "updates", "status", "notes")
        self.tree = ttk.Treeview(left, columns=cols, show="headings", selectmode="browse")
        for c, text, w, anchor, stretch in [
                ("pos", "#", 42, "e", False), ("on", "On", 40, "center", False),
                ("name", "Mod Name", 280, "w", True), ("version", "Version", 110, "w", False),
                ("updates", "Updates", 120, "w", False), ("status", "Status", 100, "w", False),
                ("notes", "Notes", 220, "w", True)]:
            self.tree.heading(c, text=text, anchor=anchor if c != "pos" else "e")
            self.tree.column(c, width=w, minwidth=36, anchor=anchor, stretch=stretch)
        self.tree.tag_configure("group", background=PANEL, foreground=MUTED, font=("Segoe UI", 9, "bold"))
        self.tree.tag_configure("off", foreground="#6d7178")
        self.tree.tag_configure("update", foreground=BLUE)
        self.tree.tag_configure("ready", foreground=GREEN)
        self.tree.tag_configure("warn", foreground=ORANGE)
        self.tree.tag_configure("bad", foreground=RED)
        sb = ttk.Scrollbar(left, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=sb.set)
        self.tree.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        self.tree.bind("<<TreeviewSelect>>", lambda e: (self._details(), self._update_buttons()))
        self.tree.bind("<Double-1>", self._on_double)
        self.tree.bind("<space>", lambda e: self.toggle())
        self.tree.bind("<Button-3>", self._context_menu)
        pane.add(left, weight=3)

        # Right-click menu: the less common actions that aren't on the toolbar.
        self.menu = tk.Menu(self, tearoff=0)
        self.menu.add_command(label="Update", command=self.update_mod)
        self.menu.add_command(label="Enable / Disable", command=self.toggle)
        self.menu.add_separator()
        self.menu.add_command(label="Add a new mod from file…", command=self.install)
        self.menu.add_command(label="Set update link…", command=self.set_link)
        self.menu.add_command(label="Remove this mod…", command=self.remove)
        self.menu.add_separator()
        self.menu.add_command(label="Open project folder", command=self.open_project)

        # Details panel: About (summary + picture), Files, Conflicts.
        right = ttk.Notebook(pane, width=400)
        about = tk.Frame(right, background=FIELD)
        self.about = about
        self.d_title = tk.Label(about, background=FIELD, foreground=FG, font=("Segoe UI", 14, "bold"),
                                anchor="w", justify="left")
        self.d_meta = tk.Label(about, background=FIELD, foreground=MUTED, font=("Segoe UI", 9),
                               anchor="w", justify="left")
        self.d_link = tk.Label(about, background=FIELD, foreground=BLUE, font=("Segoe UI", 9, "underline"),
                               anchor="w", cursor="hand2", text="")
        self.d_link.bind("<Button-1>", lambda e: self._open_nexus())
        self.d_update = tk.Label(about, background=FIELD, foreground=BLUE, font=("Segoe UI", 10, "bold"),
                                 anchor="w", justify="left")
        self.d_whatsnew = tk.Label(about, background=FIELD, foreground=FG, font=("Segoe UI", 9),
                                   anchor="nw", justify="left")
        self.d_image = tk.Label(about, background=FIELD)
        self.d_summary = tk.Label(about, background=FIELD, foreground=FG, font=("Segoe UI", 10),
                                  anchor="nw", justify="left")
        self.d_notes = tk.Label(about, background=FIELD, foreground=ORANGE, font=("Segoe UI", 9),
                                anchor="w", justify="left")
        self._pady = {self.d_title: (12, 0), self.d_meta: (2, 0), self.d_link: (2, 6),
                      self.d_update: (0, 6), self.d_whatsnew: (0, 10), self.d_image: (4, 8),
                      self.d_summary: (0, 8), self.d_notes: (0, 12)}
        for w, pady in self._pady.items():
            w.pack(fill="x", padx=14, pady=pady)
        # Optional lines (update, what's new, picture) come and go; they're always placed
        # before the next line that's showing, so the order never breaks.
        self._optional = [self.d_update, self.d_whatsnew, self.d_image]
        for w in self._optional:
            w.pack_forget()
        about.bind("<Configure>", self._wrap_details)
        self.files = dark_text(tk.Text(right, wrap="none", padx=10, pady=8, font=("Consolas", 9)))
        self.conf = dark_text(tk.Text(right, wrap="none", padx=10, pady=8, font=("Consolas", 9)))
        right.add(about, text="About")
        right.add(self.files, text="Files")
        right.add(self.conf, text="Conflicts")
        pane.add(right, weight=1)

    def _wrap_details(self, event):
        w = max(200, event.width - 30)
        for lbl in (self.d_title, self.d_meta, self.d_update, self.d_whatsnew, self.d_summary, self.d_notes):
            lbl.configure(wraplength=w)

    def _show_line(self, widget, show):
        """Show or hide one of the optional About lines, keeping the panel's order."""
        if not show:
            widget.pack_forget()
            return
        if widget.winfo_manager():
            return
        order = self._optional + [self.d_summary]
        after = order[order.index(widget) + 1:]
        anchor = next(w for w in after if w.winfo_manager())       # d_summary is always packed
        widget.pack(fill="x", padx=14, pady=self._pady[widget], before=anchor)

    def _whats_new_text(self, entries, max_lines=18):
        lines = []
        for ver, items in entries:
            lines.append(f"{ver}")
            lines += [f"  •  {x}" for x in items] or ["  •  (no notes from the author)"]
        if len(lines) > max_lines:
            lines = lines[:max_lines - 1] + ["  …more on the mod's page"]
        return "What's new\n" + "\n".join(lines)

    # ---------- data ----------

    def refresh(self):
        """Reload state and re-check every managed file (in the background)."""
        self.mgr = ops.Manager(self.cfg)
        self._meta.clear()
        self._fill()
        if self.mgr.st is None:
            return
        self._set_status("Checking files…")

        def work():
            probs = {}
            for kind, path, _who in self.mgr.verify():
                fe = self.mgr.st["files"].get(path.lower()) or next(
                    (f for f in self.mgr.st["files"].values() if f["path"] == path), None)
                if fe and fe["stack"]:
                    probs.setdefault(fe["stack"][-1], {}).setdefault(kind, []).append(path)
            self.events.put(("verified", probs))
        threading.Thread(target=work, daemon=True).start()

    def _row(self, mid, pos, shared):
        """Values and colour tag for one mod row."""
        m = self.mgr.st["mods"][mid]
        nx = self._nexus_result(mid)
        pr = self.problems.get(mid, {})

        # Download/install in progress: a bar on the row instead of the usual values.
        if mid in self.progress:
            phase, frac = self.progress[mid]
            notes = nx.get("note", "") if nx else ""
            return (pos, "✔" if m["enabled"] else "", state.display_name(m), m["version"],
                    progress_bar(frac), phase, notes), "ready"

        # Updates: ▲ version (on Nexus/GitHub), ▼ version (downloaded), up to date, not found.
        if not m["nexus_id"] and not is_github(m):
            updates = "not found"
        elif mid in self.fetching:
            updates = "downloading…"
        elif mid in self.auto_install and mid not in self.ready and nx and nx["status"] == "update":
            updates = f"{UP} {nx['latest']}  waiting…"
        elif nx is None:
            updates = "…" if self.checking else ""
        elif nx["status"] == "update":
            updates = f"{DOWN if mid in self.ready else UP} {nx['latest']}"
        elif nx["status"] == "ok":
            updates = "up to date"
        else:
            updates = "not found"

        # Status: Installed, Downloaded (update waiting), Missing, Disabled.
        if not m["enabled"]:
            status = "Disabled"
        elif pr.get("missing"):
            status = "Missing"
        elif mid in self.ready and nx and nx["status"] == "update":
            status = "Downloaded"
        else:
            status = "Installed"

        notes = []
        if pr.get("missing"):
            notes.append(f"{len(pr['missing'])} file(s) missing")
        if pr.get("edited"):
            notes.append("changed by deploy.ps1" if m.get("own") else "edited by you")
        wins, loses = shared.get(mid, (0, 0))
        if wins or loses:
            notes.append(f"shares files (wins {wins}, loses {loses})")
        if nx and nx.get("note"):
            notes.append(nx["note"])

        if not m["enabled"]:
            tag = "off"
        elif pr.get("missing"):
            tag = "bad"
        elif nx and nx["status"] == "update":
            tag = "ready" if mid in self.ready else "update"
        elif pr.get("edited") and not m.get("own"):
            tag = "warn"
        else:
            tag = ""
        return (pos, "✔" if m["enabled"] else "", state.display_name(m), m["version"],
                updates, status, "; ".join(notes)), tag

    def _fill(self):
        sel = self._selected()
        self.tree.delete(*self.tree.get_children())
        st = self.mgr.st
        if st is None:
            return
        flt = self.filter_var.get().strip().lower()
        shared = self._shared_counts()
        self._shared = shared
        self.links = self._links_ours()
        pos = {mid: i + 1 for i, mid in enumerate(st["order"])}
        self.projects = {p.key: p for p in devmods.projects(self.cfg, st)}
        if not flt or flt in APP.lower():
            self.tree.insert("", "end", iid="grp:app", open=True, tags=("group",),
                             values=("", "", "CRANKY MODMANAGER", "", "", "", ""))
            values, tag = self._app_row()
            self.tree.insert("grp:app", "end", iid=APP_ROW, values=values, tags=(tag,) if tag else ())
        for kind, title in SECTIONS:
            if kind == "dev":
                self._fill_dev(title, flt)
                continue
            mids = sorted((m for m in st["order"] if st["mods"][m]["kind"] == kind
                           and (not flt or flt in state.display_name(st["mods"][m]).lower())),
                          key=lambda m: state.display_name(st["mods"][m]).lower().lstrip("_"))
            if not mids:
                continue
            gid = f"grp:{kind}"
            self.tree.insert("", "end", iid=gid, open=True, tags=("group",),
                             values=("", "", f"{title.upper()}   ({len(mids)})", "", "", "", ""))
            for mid in mids:
                values, tag = self._row(mid, pos[mid], shared)
                self.tree.insert(gid, "end", iid=mid, values=values, tags=(tag,) if tag else ())
        if sel and self.tree.exists(sel):
            self.tree.selection_set(sel)
            self.tree.see(sel)
        if not self.busy and not self.checking:
            self._set_status(self._summary())
        self._update_buttons()

    def _app_row(self):
        u = self.app_update
        if self.app_progress is not None:
            return ("", "", APP, __version__, progress_bar(self.app_progress), "Downloading", ""), "ready"
        if u:
            return ("", "", APP, __version__, f"{UP} {u['number']}", "Running",
                    "" if selfupdate.can_install() else "running from source"), "update"
        if self.app_error:
            return ("", "", APP, __version__, "check failed", "Running", self.app_error), "warn"
        return ("", "", APP, __version__, "up to date" if self.app_checked else ("…" if self.checking else ""),
                "Running", ""), ""

    def _paint_app(self):
        if self.tree.exists(APP_ROW):
            values, tag = self._app_row()
            self.tree.item(APP_ROW, values=values, tags=(tag,) if tag else ())

    def _paint_row(self, mid):
        """Redraw just one mod's row (progress updates), not the whole list."""
        st = self.mgr.st
        if not st or mid not in st["mods"] or not self.tree.exists(mid):
            return
        values, tag = self._row(mid, st["order"].index(mid) + 1, getattr(self, "_shared", {}))
        self.tree.item(mid, values=values, tags=(tag,) if tag else ())

    def _set_progress(self, mid, phase, frac):
        if mid is None:
            return
        old = self.progress.get(mid)
        self.progress[mid] = (phase, frac)
        if not old or old[0] != phase or int(old[1] * 100) != int(frac * 100):
            self._paint_row(mid)

    def _fill_dev(self, title, flt):
        """Development: project folders without an installed release (deploy.ps1 puts them in)."""
        projs = sorted((p for p in self.projects.values()
                        if not flt or flt in state.display_name({"name": p.name, "version": p.version}).lower()),
                       key=lambda p: p.name.lower())
        if not projs:
            return
        gid = "grp:dev"
        self.tree.insert("", "end", iid=gid, open=True, tags=("group",),
                         values=("", "", f"{title.upper()}   ({len(projs)})", "", "", "", ""))
        for p in projs:
            note = {"Deployed": "deployed by deploy.ps1",
                    "Out of date": "your source changed: run deploy.ps1",
                    "Not deployed": "run deploy.ps1 to put it in the game"}[p.status]
            tag = {"Deployed": "", "Out of date": "warn", "Not deployed": "off"}[p.status]
            self.tree.insert(gid, "end", iid=p.key, tags=(tag,) if tag else (), values=(
                "", "✔" if p.status != "Not deployed" else "",
                state.display_name({"name": p.name, "version": p.version}), p.version,
                "not found", p.status, note))

    def _selected_project(self):
        s = self.tree.selection()
        return self.projects.get(s[0]) if s and s[0].startswith("dev:") else None

    def _update_buttons(self):
        """Update is on when the selected mod has an update (and isn't already downloading)."""
        if self.busy:
            return
        mid = self._selected()
        nx = self._nexus_result(mid) if mid else None
        has_update = bool(nx and nx["status"] == "update")
        m = self.mgr.st["mods"].get(mid) if (mid and self.mgr.st) else None
        # With Nexus links off, a downloaded update waits for you: the button says Install.
        manual_ready = bool(m and mid in self.ready and not is_github(m) and not self.links)
        self.buttons["Update"].configure(text="Install" if manual_ready else "Update")
        enabled = {
            "Check updates": not self.checking and self.mgr.st is not None,
            "Update": (has_update and mid not in self.fetching)
                      or (self._app_selected() and bool(self.app_update) and self.app_progress is None),
            "Update all": bool(self._updatable()),
            "Add mod": self.mgr.st is not None,
            "Enable / Disable": bool(mid),
            "Verify": self.mgr.st is not None,
            "Game folder": True,
            "Launch game": True,
            "Settings": True,
        }
        n_up = len(self._updatable())
        self.buttons["Update all"].configure(text=f"Update all ({n_up})" if n_up else "Update all")
        for label, b in self.buttons.items():
            b.state(["!disabled"] if enabled.get(label, True) else ["disabled"])
        self.menu.entryconfigure(0, state="normal" if enabled["Update"] else "disabled",
                                 label="Install" if manual_ready else "Update")
        for i in (1, 4, 5):          # Enable/Disable, Set update link, Remove
            self.menu.entryconfigure(i, state="normal" if mid else "disabled")
        self.menu.entryconfigure(7, state="normal" if self._selected_project() else "disabled")

    def _on_double(self, event):
        row = self.tree.identify_row(event.y)
        if row and row.startswith("dev:"):
            self.open_project()
            return "break"
        if row and not row.startswith("grp:"):
            self.toggle()
            return "break"
        return None          # section rows: default (collapse/expand)

    def _context_menu(self, event):
        row = self.tree.identify_row(event.y)
        if row and not row.startswith("grp:"):
            self.tree.selection_set(row)
            self.tree.focus(row)
            self._details()
        self._update_buttons()
        self.menu.tk_popup(event.x_root, event.y_root)

    def _summary(self):
        st = self.mgr.st
        n_on = sum(m["enabled"] for m in st["mods"].values())
        s = f"{len(st['mods'])} mods, {n_on} enabled. # is install order: if two mods share a file, the higher # wins."
        if self.nexus.get("checked"):
            n_up = sum(1 for k in st["mods"] if (r := self._nexus_result(k)) and r["status"] == "update")
            when = dt.datetime.fromisoformat(self.nexus["checked"])
            s += f"     {UP} {n_up} update(s) available     {DOWN} {len(self.ready)} downloaded" \
                 f"     (checked {when:%b %d %H:%M})"
        return s

    def _nexus_result(self, mid):
        """Cached Nexus result for a mod, ignored if the mod's version changed since the check."""
        if not mid or not self.mgr.st:
            return None
        r = self.nexus.get("results", {}).get(mid)
        m = self.mgr.st["mods"].get(mid)
        if not r or not m or r.get("checked_version") != m["version"] or r.get("nexus_id") != m["nexus_id"]:
            return None
        return r

    def _shared_counts(self):
        out = {}
        for fe in self.mgr.st["files"].values():
            if len(fe["stack"]) > 1:
                for m in fe["stack"]:
                    w, l = out.get(m, (0, 0))
                    out[m] = (w + 1, l) if m == fe["stack"][-1] else (w, l + 1)
        return out

    def _selected(self):
        """The selected managed mod's id (not section rows or development projects)."""
        s = self.tree.selection()
        return s[0] if s and not s[0].startswith(("grp:", "dev:", "app:")) else None

    def _app_selected(self):
        s = self.tree.selection()
        return bool(s) and s[0] == APP_ROW

    # ---------- details panel ----------

    def _modinfo(self, m):
        """description / author / screenshot bytes from the mod's modinfo.ini, if it has one."""
        k = (m["archive"], m["option_root"])
        if k in self._meta:
            return self._meta[k]
        meta = {}
        try:
            with zipfile.ZipFile(self.cfg["library_dir"] / m["archive"]) as z:
                names = {n.replace("\\", "/").lower(): n for n in z.namelist()}
                prefix = (m["option_root"] + "/") if m["option_root"] else ""
                mi = names.get((prefix + "modinfo.ini").lower())
                if mi:
                    info = archive.parse_modinfo(z.read(mi).decode("utf-8", "replace"))
                    meta.update(description=info.get("description", ""), author=info.get("author", ""))
                    shot = info.get("screenshot")
                    if shot and (prefix + shot).replace("\\", "/").lower() in names:
                        meta["image"] = z.read(names[(prefix + shot).replace("\\", "/").lower()])
        except (OSError, zipfile.BadZipFile, KeyError):
            pass
        self._meta[k] = meta
        return meta

    def _details(self):
        mid = self._selected()
        st = self.mgr.st
        for t in (self.files, self.conf):
            t.configure(state="normal")
            t.delete("1.0", "end")
        self._show_image(None)
        proj = self._selected_project()
        if proj:
            return self._details_project(proj)
        if self._app_selected():
            return self._details_app()
        if not (mid and st and mid in st["mods"]):
            for lbl in (self.d_title, self.d_meta, self.d_link, self.d_update, self.d_summary, self.d_notes):
                lbl.configure(text="")
            self._show_line(self.d_update, False)
            self._show_line(self.d_whatsnew, False)
            self.d_title.configure(text="Select a mod" if st else "")
            for t in (self.files, self.conf):
                t.configure(state="disabled")
            return

        m = st["mods"][mid]
        nx = self._nexus_result(mid) or self.nexus.get("results", {}).get(mid) or {}
        meta = self._modinfo(m)
        self.d_title.configure(text=state.display_name(m))
        bits = []
        author = meta.get("author") or nx.get("author")
        if author:
            bits.append(f"by {author}")
        bits.append(f"version {m['version'] or '?'}")
        bits.append("enabled" if m["enabled"] else "disabled")
        bits.append(f"#{st['order'].index(mid) + 1}")
        self.d_meta.configure(text="   ·   ".join(bits))
        if is_github(m):
            self.d_link.configure(text=f"Open on GitHub ({m['source']['repo']})")
        else:
            self.d_link.configure(text=f"Open on Nexus (mod {m['nexus_id']})" if m["nexus_id"] else "")

        upd = ""
        cur = self._nexus_result(mid)
        if cur and cur["status"] == "update":
            where = "GitHub" if is_github(m) else "Nexus"
            if mid in self.ready:
                btn = "Install" if (not is_github(m) and not self.links) else "Update"
                upd = f"{DOWN} {cur['latest']} downloaded: press {btn}"
                self.d_update.configure(foreground=GREEN)
            elif mid in self.fetching:
                upd = f"Downloading {cur['latest']} from GitHub…"
                self.d_update.configure(foreground=BLUE)
            elif mid in self.auto_install:
                upd = f"Waiting for {cur['latest']}: press Slow download on Nexus; it installs as soon as it arrives"
                self.d_update.configure(foreground=BLUE)
            else:
                how = "press Update to download and install it" if (is_github(m) or self.links) \
                      else "press Update to open the download page, then Install once it's downloaded"
                upd = f"{UP} {cur['latest']} on {where}" + \
                      (f" (uploaded {cur['uploaded']})" if cur.get("uploaded") else "") + f": {how}"
                self.d_update.configure(foreground=BLUE)
        self.d_update.configure(text=upd)
        self._show_line(self.d_update, bool(upd))

        # What's new: the changelog for every version between yours and the latest.
        news = cur.get("whats_new") if cur and cur["status"] == "update" else None
        if cur and cur["status"] == "update" and news is not None:
            if not news:
                news = [[cur["latest"], []]]
            self.d_whatsnew.configure(text=self._whats_new_text(news))
            self._show_line(self.d_whatsnew, True)
        else:
            self._show_line(self.d_whatsnew, False)

        self.d_summary.configure(text=meta.get("description") or nx.get("summary")
                                 or (CORE_SUMMARY if m["kind"] == "core" else "No description."))

        notes = []
        pr = self.problems.get(mid, {})
        for p in pr.get("missing", []):
            notes.append(f"missing: {p}")
        for p in pr.get("edited", []):
            notes.append(f"edited: {p}")
        if cur and cur.get("note"):
            notes.append(cur["note"])
        if m.get("own"):
            notes.append("Your own release: deploy.ps1 may refresh its files while you test.")
        self.d_notes.configure(text="\n".join(notes))

        # Picture: the mod's own screenshot, else its main Nexus picture (fetched once, cached).
        if meta.get("image"):
            self._show_image(meta["image"])
        elif nx.get("picture_url") and m["nexus_id"]:
            cached = self._cached_picture(m["nexus_id"])
            if cached:
                self._show_image(cached)
            else:
                url, nid = nx["picture_url"], m["nexus_id"]

                def fetch():
                    try:
                        p = nexus.picture(url, self.cfg["data_dir"], nid)
                        self.events.put(("image", (mid, p)))
                    except Exception:  # noqa: BLE001 - a missing picture isn't worth an error
                        pass
                threading.Thread(target=fetch, daemon=True).start()

        for mf in sorted(m["files"].values(), key=lambda f: f["path"].lower()):
            self.files.insert("end", mf["path"] + "\n")
        confl = self.mgr.conflicts(mid)
        if not confl:
            self.conf.insert("end", "No files shared with other mods.")
        for path, winner, others in confl:
            who = ", ".join(state.display_name(st["mods"][o]) for o in others)
            state_txt = "wins" if winner == mid else f"loses to {state.display_name(st['mods'][winner])}"
            self.conf.insert("end", f"{state_txt:<28} {path}   (also in: {who})\n")
        for t in (self.files, self.conf):
            t.configure(state="disabled")

    def _details_app(self):
        u = self.app_update
        self.d_title.configure(text=APP)
        self.d_meta.configure(text=f"version {__version__}   ·   by Back to the Flux")
        self.d_link.configure(text=f"Open on GitHub ({selfupdate.REPO})")
        if u:
            how = "press Update: it closes, updates and reopens" if selfupdate.can_install() else \
                  "you're running from source: update it with git"
            self.d_update.configure(text=f"{UP} {u['number']} on GitHub (uploaded {u['date']}): {how}",
                                    foreground=BLUE)
            self._show_line(self.d_update, True)
            self.d_whatsnew.configure(text=self._whats_new_text(u.get("whats_new") or [[u["number"], []]]))
            self._show_line(self.d_whatsnew, True)
        elif self.app_error:
            self.d_update.configure(text=f"Couldn't check GitHub for a new version: {self.app_error}. "
                                         "Press Check updates to try again.", foreground=ORANGE)
            self._show_line(self.d_update, True)
            self._show_line(self.d_whatsnew, False)
        else:
            self.d_update.configure(text="")
            self._show_line(self.d_update, False)
            self._show_line(self.d_whatsnew, False)
        self.d_summary.configure(text=APP_SUMMARY)
        self.d_notes.configure(text=f"Folder: {config.ROOT}")
        self.conf.insert("end", "Cranky ModManager doesn't install files into the game itself.")
        for t in (self.files, self.conf):
            t.configure(state="disabled")

    def _details_project(self, p):
        self.d_title.configure(text=state.display_name({"name": p.name, "version": p.version}))
        bits = [f"by {p.author}"] if p.author else []
        bits += [f"version {p.version or '?'}", p.status.lower()]
        self.d_meta.configure(text="   ·   ".join(bits))
        self.d_link.configure(text=f"Open project folder ({p.folder})")
        self.d_update.configure(text="")
        self._show_line(self.d_update, False)
        self._show_line(self.d_whatsnew, False)
        if p.screenshot:
            self._show_image(p.screenshot)
        self.d_summary.configure(text=p.description or "No description.")
        hint = {"Deployed": "In development. deploy.ps1 put it in the game and the game copy matches your source.",
                "Out of date": "Your source has changed since the last deploy: run deploy.ps1 "
                               "(then Reset Scripts in the REFramework menu).",
                "Not deployed": "Not in the game yet: run deploy.ps1 to try it."}[p.status]
        self.d_notes.configure(text=hint)
        for gp, _src, s in p.files:
            self.files.insert("end", f"{gp}   ({ {'same': 'deployed', 'differs': 'game copy differs', 'missing': 'not in game'}[s] })\n")
        self.conf.insert("end", "Development projects are managed by deploy.ps1, not by Cranky ModManager.")
        for t in (self.files, self.conf):
            t.configure(state="disabled")

    def _cached_picture(self, nid):
        d = self.cfg["data_dir"] / "images"
        hits = list(d.glob(f"nexus-{nid}.*")) if d.exists() else []
        return hits[0] if hits else None

    def _show_image(self, src):
        """src: bytes, a Path, or None to clear."""
        if src is None:
            self._photo = None
            self.d_image.configure(image="", text="")
            self._show_line(self.d_image, False)   # no gap where a picture would be
            return
        self._show_line(self.d_image, True)
        try:
            from PIL import Image, ImageTk
            img = Image.open(io.BytesIO(src) if isinstance(src, bytes) else src)
            img.load()
            width = max(240, self.about.winfo_width() - 30)
            img.thumbnail((width, int(width * 0.62)))
            self._photo = ImageTk.PhotoImage(img)
            self.d_image.configure(image=self._photo)
        except Exception:  # noqa: BLE001 - unreadable picture: just show none
            self._photo = None
            self.d_image.configure(image="")
            self._show_line(self.d_image, False)

    # ---------- actions ----------

    def _need_mod(self):
        mid = self._selected()
        if not mid and self._selected_project():
            messagebox.showinfo(APP, "Development projects are put into the game by deploy.ps1, "
                                     "not by Cranky ModManager.")
        elif not mid:
            messagebox.showinfo(APP, "Select a mod first.")
        return mid

    def toggle(self):
        mid = self._need_mod()
        if mid and not self.busy:
            m = self.mgr.st["mods"][mid]
            self._run_plan(self.mgr.plan_disable(mid) if m["enabled"] else self.mgr.plan_enable(mid), row=mid)

    def remove(self):
        mid = self._need_mod()
        if mid and not self.busy:
            name = state.display_name(self.mgr.st["mods"][mid])
            self._run_plan(self.mgr.plan_remove(mid),
                           confirm=f"Remove {name}?\n\nIts files are taken out of the game and its archive "
                                   "is deleted from the library (you'd need to download it again).")

    def set_link(self):
        """Point a mod at its Nexus page or GitHub repository, so it gets update checks."""
        mid = self._need_mod()
        if not mid or self.busy:
            return
        m = self.mgr.st["mods"][mid]
        if is_github(m):
            cur = f"https://github.com/{m['source']['repo']}"
        else:
            cur = f"https://www.nexusmods.com/{self.cfg['nexus_game']}/mods/{m['nexus_id']}" if m["nexus_id"] else ""
        res = link_dialog(self, state.display_name(m), cur, m.get("source_date", ""))
        if res is None:
            return
        url, date = res
        if date:
            try:
                dt.date.fromisoformat(date)
            except ValueError:
                messagebox.showerror(APP, "The date should look like 2026-11-12.")
                return
        if "github.com" in url.lower():
            repo = known.parse_repo(url)
            if not repo:
                messagebox.showerror(APP, f"Can't find a GitHub repository (owner/name) in:\n{url}")
                return
            old = m.get("source") or {}
            asset = old["asset"] if old.get("repo", "").lower() == repo.lower() else \
                ((known.find(info={"github": repo}) or {}).get("asset") or "*.zip")
            self.mgr.set_github(mid, repo, asset, source_date=date or None)
            self.refresh()
            self.check_mods([mid])
            return
        nid = nexus.parse_mod_ref(url) if url else 0
        if nid is None:
            messagebox.showerror(APP, f"Can't find a Nexus mod number or GitHub repository in:\n{url}")
            return
        self.mgr.set_nexus(mid, nid, source_date=date)
        self.refresh()
        if nid:
            self.check_mods([mid])

    def install(self):
        """Add a new mod (or any archive) from a file you pick. In the right-click menu."""
        if self.busy or self.mgr.st is None:
            return
        paths = filedialog.askopenfilenames(
            parent=self, title="Add mods from archives",
            initialdir=str(self.downloads),
            filetypes=[("Mod archives", "*.zip *.7z *.rar"), ("All files", "*.*")])
        self._install_queue = [(Path(p), None, None) for p in paths]
        self._install_next()

    def _install_next(self):
        """Install the queued archives one by one.
        Queue items are (path, mod id to replace or None, extra fields for the mod or None)."""
        if not getattr(self, "_install_queue", None):
            return
        orig, replace, meta = self._install_queue.pop(0)
        self._set_status(f"Reading {orig.name}…")
        self.update_idletasks()
        try:
            src = self.mgr.prepare(orig)          # .7z/.rar -> .zip
        except SystemExit as e:
            messagebox.showerror(APP, f"{orig.name}\n\n{e}")
            return self._install_next()
        lay = archive.read_layout(src)
        if lay.error or not lay.options:
            messagebox.showerror(APP, f"{orig.name}\n\n{lay.error or 'nothing to install'}")
            return self._install_next()
        option = None
        if len(lay.options) > 1:
            option = pick_option(self, orig, lay)
            if option is None:
                return self._install_next()
        if replace is None:
            replace = self._update_target(orig, lay, option)
            if replace is False:
                return self._install_next()
        plan = self.mgr.plan_install(src, option, replace or None, meta=meta)
        # Once installed, the download is cleaned up: an update from Downloads goes to the
        # Recycle Bin; anything the manager downloaded itself (data/downloads) is deleted.
        recycle = orig if (replace and self.ready.get(replace) == orig) or self._ours(orig) else None
        self._run_plan(plan, then=self._install_next, recycle=recycle, row=replace or None)

    def _update_target(self, src, lay, option):
        """Is this archive a new version of an installed mod? Returns its id, None, or False (cancel)."""
        nn = nexus_names.parse(src.stem)
        opt = next((o for o in lay.options if o.root == (option or lay.options[0].root)), lay.options[0])
        new_name = (opt.info.get("name") or (nn.name if nn else src.stem)).lower()
        st = self.mgr.st
        cands = [k for k, m in st["mods"].items()
                 if (nn and m["nexus_id"] == nn.mod_id) or state.display_name(m).lower() == new_name
                 or m["name"].lower() == new_name]
        if len(cands) > 1:     # e.g. Bestiary and Bestiary Variant Spawns share a Nexus id
            named = [k for k in cands if state.display_name(st["mods"][k]).lower() in new_name
                     or new_name.startswith(state.display_name(st["mods"][k]).lower())]
            named.sort(key=lambda k: -len(state.display_name(st["mods"][k])))
            cands = named[:1] or cands
        if not cands:
            return None
        if len(cands) == 1:
            m = st["mods"][cands[0]]
            ans = messagebox.askyesnocancel(
                APP, f"{src.name}\n\nlooks like a new version of {state.display_name(m)} "
                     f"({m['version'] or '?'}).\n\nYes: replace it (keeps its place in the order)\n"
                     f"No: install as a separate mod")
            return False if ans is None else (cands[0] if ans else None)
        return pick_update(self, src, [(k, st["mods"][k]) for k in cands])

    def open_game(self):
        os.startfile(self.cfg["game_dir"])

    def _can_reinstall(self):
        """After Uninstall all, until those mods are back on."""
        st = self.mgr.st
        return bool(st) and any(m in st["mods"] and not st["mods"][m]["enabled"]
                                for m in st.get("uninstalled_all", []))

    def can_uninstall_all(self):
        st = self.mgr.st
        return st is not None and (self._can_reinstall() or any(m["enabled"] for m in st["mods"].values()))

    def uninstall_all(self):
        """In Settings: take every mod out (vanilla game), or put the same ones back."""
        if self.busy or self.mgr.st is None:
            if self.busy:
                messagebox.showinfo(APP, "Wait for the current install to finish first.")
            return
        if self._can_reinstall():
            self._run_plan(self.mgr.plan_reinstall_all())
        else:
            n = sum(m["enabled"] for m in self.mgr.st["mods"].values())
            self._run_plan(self.mgr.plan_uninstall_all(),
                           confirm=f"Take all {n} mods out of the game (vanilla)?\n\n"
                                   "They stay in the library. Settings then offers Reinstall all mods to "
                                   "put the same ones back, with your edited settings.")

    def open_settings(self):
        from . import settings
        if settings.open_settings(self):
            self.cfg = config.load()
            self.downloads = Path(self.cfg["downloads_dir"])
            self._sizes.clear()
            self.refresh()
            self._set_status("Settings saved.")

    def launch_game(self):
        if self.busy:
            messagebox.showinfo(APP, "Wait for the current install to finish first.")
            return
        if ops.game_running():
            messagebox.showinfo(APP, "Dragon's Dogma 2 is already running.")
            return
        os.startfile(f"steam://rungameid/{self.cfg.get('steam_appid', 2054970)}")
        self._set_status("Starting Dragon's Dogma 2 through Steam…")

    # ---------- Nexus ----------

    def check_updates(self):
        if self.checking or self.mgr.st is None:
            return
        self.checking = True
        self._update_buttons()
        st = self.mgr.st

        def work():
            err, res, left = None, {}, None
            try:
                res, left = nexus.check_all(
                    st, self.cfg["nexus_game"],
                    progress=lambda i, n, name: self.events.put(("log", f"Checking Nexus {i}/{n}: {name}")))
            except nexus.NexusError as e:
                err = str(e)
            self.events.put(("log", "Checking GitHub…"))
            res.update(github.check_all(st))       # RE Framework nightlies and GitHub mods
            try:
                self.events.put(("appcheck", selfupdate.check()))
            except Exception as e:  # noqa: BLE001 - shown on its row and logged; tried again next check
                self.events.put(("appcheck", {"error": str(e) or type(e).__name__}))
            nexus.save_cache(self.cfg["data_dir"], res, left)
            self.events.put(("nexus", err))
        threading.Thread(target=work, daemon=True).start()

    def check_mods(self, ids):
        """Re-check just these mods (after an update or a new install), in the background."""
        st = self.mgr.st
        mini = {"mods": {k: st["mods"][k] for k in ids if k in st["mods"]}}
        if not mini["mods"]:
            return

        def work():
            res, left = {}, None
            try:
                res, left = nexus.check_all(mini, self.cfg["nexus_game"])
            except nexus.NexusError:
                pass
            try:
                res.update(github.check_all(mini))
            except Exception:  # noqa: BLE001 - the next full check will catch up
                pass
            if res:
                nexus.merge_cache(self.cfg["data_dir"], res, left)
            self.events.put(("rechecked", list(res)))
        threading.Thread(target=work, daemon=True).start()

    def update_mod(self):
        """One button: install the update if it's downloaded; otherwise get it (and, when the
        download comes to us, install it as soon as it arrives)."""
        if self._app_selected():
            return self.update_self()
        mid = self._need_mod()
        if not mid or self.busy:
            return
        m = self.mgr.st["mods"][mid]
        nx = self._nexus_result(mid) or {}
        if nx.get("status") != "update":
            return
        name = state.display_name(m)
        if mid in self.ready:
            return self._start_install(mid)
        if is_github(m):
            self.auto_install.add(mid)
            return self._fetch_github(mid)
        if not m["nexus_id"]:
            return
        self.links = self._links_ours()
        webbrowser.open(nexus.files_url(self.cfg["nexus_game"], m["nexus_id"], nx.get("file_id"),
                                        mod_manager=self.links))
        if self.links:
            self.auto_install.add(mid)
            self._set_status(f"On Nexus, press Slow download for {name}. It installs as soon as it arrives.")
        else:
            self._set_status(f"Download {name} on Nexus (Manual download), then press Install here.")
        self._fill()
        self._details()

    def _next_github(self):
        """Start the next queued GitHub download, if nothing else is downloading."""
        while self._gh_queue and not self.fetching and not self.nxm_active:
            mid = self._gh_queue.pop(0)
            self.progress.pop(mid, None)
            if mid in self.mgr.st["mods"]:
                self._fetch_github(mid)

    def update_self(self):
        """Download the new Cranky ModManager, then close; a helper swaps the files and reopens it."""
        u = self.app_update
        if not u or self.app_progress is not None:
            return
        if not selfupdate.can_install():
            messagebox.showinfo(APP, f"Version {u['number']} is out, but this copy runs from source "
                                     "(Python). Update it with git, or use the exe.")
            return
        if self.busy or self.fetching or self.nxm_active:
            messagebox.showinfo(APP, "Wait for the current download or install to finish first.")
            return
        if not messagebox.askyesno(APP, f"Update {APP} from {__version__} to {u['number']}?\n\n"
                                        "It downloads the new version, closes, updates and reopens. "
                                        "Your mods and settings aren't touched."):
            return
        self.app_progress = 0.0
        self._paint_app()
        self._update_buttons()
        data = self.cfg["data_dir"]

        def work():
            try:
                app_dir = selfupdate.download(
                    u, data, progress=lambda d, t: self.events.put(("appprog", d / t if t else 0)))
                self.events.put(("appready", (app_dir, None)))
            except Exception as e:  # noqa: BLE001 - shown to the user
                self.events.put(("appready", (None, str(e))))
        threading.Thread(target=work, daemon=True).start()

    def _updatable(self):
        """Mods with an update waiting that aren't already on their way."""
        st = self.mgr.st
        if st is None:
            return []
        return [k for k in st["order"] if (r := self._nexus_result(k)) and r["status"] == "update"
                and k not in self.fetching and k not in self.auto_install
                and k not in getattr(self, "_gh_queue", [])]

    def update_all(self):
        """Update every mod that has one. GitHub mods download and install by themselves, one at a
        time. Nexus (free accounts) needs a click per file, so their pages open together: press
        Slow download on each and they install as they arrive."""
        mids = self._updatable()
        if not mids:
            return
        st = self.mgr.st
        self.links = self._links_ours()
        ready = [k for k in mids if k in self.ready]
        gh = [k for k in mids if k not in ready and is_github(st["mods"][k])]
        nx = [k for k in mids if k not in ready and k not in gh and st["mods"][k]["nexus_id"]]
        if nx:
            names = "\n".join(f"  {state.display_name(st['mods'][k])}" for k in nx)
            how = ("press Slow download on each. They download one at a time and install as they arrive."
                   if self.links else "download each one (Manual download). They install as they arrive.")
            if not messagebox.askyesno(APP, f"These come from Nexus, which needs a click per file:\n\n{names}\n\n"
                                            f"Open their {len(nx)} download page(s)? Then {how}"):
                nx = []
        for k in ready + gh + nx:
            self.auto_install.add(k)
        for k in gh:
            self._fetch_github(k)                    # queued: one download at a time
        for k in nx:
            m = st["mods"][k]
            webbrowser.open(nexus.files_url(self.cfg["nexus_game"], m["nexus_id"],
                                            (self._nexus_result(k) or {}).get("file_id"), mod_manager=self.links))
        if ready and not self.busy:
            self._start_install(ready[0])            # the rest follow, one at a time
        parts = []
        if ready:
            parts.append(f"{len(ready)} already downloaded")
        if gh:
            parts.append(f"{len(gh)} from GitHub")
        if nx:
            parts.append(f"{len(nx)} from Nexus (waiting for your clicks)")
        if parts:
            self._set_status("Updating: " + ", ".join(parts) + ".")
        self._fill()
        self._details()

    def _links_ours(self):
        """Do Nexus 'Mod Manager Download' links come to us?"""
        return nxm.is_ours(nxm.read_command() or "")

    def _fetch_github(self, mid):
        """Download the newest release asset straight from GitHub into data/downloads."""
        nx = self._nexus_result(mid)
        if not nx or nx["status"] != "update" or not nx.get("github"):
            messagebox.showinfo(APP, "No newer build on GitHub. Press Check updates first.")
            return
        if mid in self.fetching or mid in self.ready:
            return
        if self.fetching or self.nxm_active:         # downloads go one at a time
            if mid not in self._gh_queue:
                self._gh_queue.append(mid)
                self._set_progress(mid, "Queued", 0.0)
            return
        m = self.mgr.st["mods"][mid]
        rel = nx["github"]
        self.fetching.add(mid)
        self._fill()
        self._details()

        self._set_progress(mid, "Downloading", 0.0)

        def work():
            try:
                p = github.download(rel, m, self.gh_dir,
                                    progress=lambda d, t: self.events.put(("dlprog", (mid, d, t))))
                self.events.put(("gh_ready", (mid, p, None)))
            except Exception as e:  # noqa: BLE001 - shown to the user
                self.events.put(("gh_ready", (mid, None, str(e))))
        threading.Thread(target=work, daemon=True).start()

    # ---------- Nexus links handed over by nxm_handler ----------

    def _poll_nxm_queue(self):
        try:
            self._nxm_pending += nxm.dequeue(self.cfg["data_dir"])
            if self._nxm_pending and not self.nxm_active and not self.fetching:
                self._start_nxm(self._nxm_pending.pop(0))
        finally:
            self.after(1000, self._poll_nxm_queue)

    def _mid_for_link(self, link):
        """Which installed mod a Nexus link's file belongs to (None for a new mod)."""
        cands = [k for k, m in self.mgr.st["mods"].items() if m["nexus_id"] == link.mod_id]
        exact = [k for k in cands if (self._nexus_result(k) or {}).get("file_id") == link.file_id]
        if exact:
            return exact[0]
        pending = [k for k in cands if (self._nexus_result(k) or {}).get("status") == "update"]
        return (pending or cands or [None])[0] if len(pending or cands) == 1 else None

    def _start_nxm(self, url):
        try:
            link = nxm.parse(url)
        except nxm.NxmError as e:
            messagebox.showerror(APP, str(e))
            return
        mid = self._mid_for_link(link)
        self.nxm_active = True
        if mid:
            if (self._nexus_result(mid) or {}).get("status") == "update":
                self.auto_install.add(mid)         # clicked download for an update: finish the job
            self._set_progress(mid, "Downloading", 0.0)
            self.tree.see(mid)
        self._set_status(f"Downloading Nexus mod {link.mod_id}…")

        def work():
            try:
                p = nxm.download(link, self.gh_dir,
                                 progress=lambda d, t: self.events.put(("dlprog", (mid, d, t))))
                ops._log_line(self.cfg["data_dir"], f"Downloaded {p.name} from a Nexus link")
                self.events.put(("nxm_done", (mid, p, None)))
            except Exception as e:  # noqa: BLE001 - shown to the user
                self.events.put(("nxm_done", (mid, None, str(e))))
        threading.Thread(target=work, daemon=True).start()

    def _github_ready(self):
        """Finished GitHub downloads for mods whose update is still pending."""
        out = {}
        for k, m in (self.mgr.st or {}).get("mods", {}).items():
            nx = self._nexus_result(k)
            if is_github(m) and nx and nx["status"] == "update":
                f = github.find_ready(m, nx["latest"], self.gh_dir)
                if f:
                    out[k] = f
        return out

    def open_project(self):
        p = self._selected_project()
        if p:
            os.startfile(p.folder)

    def _open_nexus(self):
        if self._selected_project():
            return self.open_project()
        if self._app_selected():
            return webbrowser.open(github.releases_url(selfupdate.REPO))
        mid = self._selected()
        if mid and is_github(self.mgr.st["mods"][mid]):
            webbrowser.open(github.releases_url(self.mgr.st["mods"][mid]["source"]["repo"]))
            return
        if mid and self.mgr.st["mods"][mid]["nexus_id"]:
            webbrowser.open(f"https://www.nexusmods.com/{self.cfg['nexus_game']}/mods/"
                            f"{self.mgr.st['mods'][mid]['nexus_id']}")

    # ---------- Downloads ----------
    #
    # A file in Downloads counts as "downloaded" for a mod when:
    #   * Nexus says the mod has an update, and
    #   * the file's name carries that mod's Nexus id and that exact update version, and
    #   * its name matches the mod's (other games reuse the same mod ids).
    # Nothing else in Downloads is looked at, so no list of seen files is needed.

    def _download_files(self):
        try:
            return [f for f in self.downloads.iterdir() if f.is_file() and f.suffix.lower() in DOWNLOAD_EXTS]
        except OSError:
            return []

    def _match_download(self, f: Path):
        """The mod whose pending Nexus update this file is, or None."""
        nn = nexus_names.parse(f.stem)
        if not nn or not self.mgr.st:
            return None
        dl = simple(nn.name)
        best = None
        for k, m in self.mgr.st["mods"].items():
            nx = self._nexus_result(k)
            if m["nexus_id"] != nn.mod_id or not nx or nx["status"] != "update":
                continue
            if simple(nn.version) != simple(nx.get("latest") or ""):
                continue
            names = {simple(state.display_name(m)), simple(nexus.file_name_hint(m)),
                     simple(nx.get("file_name") or "")} - {""}
            hits = [n for n in names if dl == n or dl.startswith(n) or n.startswith(dl)]
            if not hits:
                continue
            # Closest name wins: 'Bestiary' must not go to 'Bestiary Variant Spawns'.
            score = (dl in hits, -min(abs(len(n) - len(dl)) for n in hits))
            if not best or score > best[0]:
                best = (score, k)
        return best[1] if best else None

    def _poll_downloads(self):
        try:
            if not self.busy and self.mgr.st is not None:
                ready = {}
                for f in self._download_files():
                    try:
                        size = f.stat().st_size
                    except OSError:
                        continue
                    settled = self._sizes.get(f) == size      # unchanged since the last poll
                    self._sizes[f] = size
                    if not settled:
                        continue
                    mid = self._match_download(f)
                    if mid and (mid not in ready or f.stat().st_mtime > ready[mid].stat().st_mtime):
                        ready[mid] = f                     # newest file wins if there are two
                ready.update(self._github_ready())
                # Files from Nexus "Mod Manager Download" links land in data/downloads.
                new_mods = []
                for f in self._nxm_files():
                    try:
                        size = f.stat().st_size
                    except OSError:
                        continue
                    settled = self._sizes.get(f) == size
                    self._sizes[f] = size
                    if not settled:
                        continue
                    mid = self._match_download(f)
                    if mid:
                        ready[mid] = f              # prefer our own copy over one in Downloads
                    elif self._already_installed(f):
                        f.unlink(missing_ok=True)   # a leftover duplicate of what's installed
                        ops._log_line(self.cfg["data_dir"], f"Removed {f.name}: that version is installed")
                    elif f not in self._offered:
                        new_mods.append(f)
                if ready != self.ready:
                    self.ready = ready
                    self._fill()
                    self._details()
                # Update pressed earlier and the download has now arrived: install it.
                waiting = [m for m in self.auto_install if m in self.ready]
                if waiting and not self._prompting:
                    self._start_install(waiting[0])          # one at a time; the next poll does the rest
                elif new_mods and not self._prompting:
                    self._offer_new(new_mods)
        finally:
            self.after(3000, self._poll_downloads)

    def _nxm_files(self):
        """Archives from Nexus links (named like Nexus downloads; not GitHub nightlies)."""
        try:
            return [f for f in self.gh_dir.iterdir() if f.is_file() and f.suffix.lower() in DOWNLOAD_EXTS
                    and nexus_names.parse(f.stem)]
        except OSError:
            return []

    def _already_installed(self, f: Path):
        """Is this Nexus download a version you already have installed?"""
        nn = nexus_names.parse(f.stem)
        if not nn:
            return False
        return any(m["nexus_id"] == nn.mod_id and simple(m["version"]) == simple(nn.version)
                   for m in self.mgr.st["mods"].values())

    def _offer_new(self, files):
        """A Nexus link downloaded a mod you don't have: offer to install it."""
        self._prompting = True
        try:
            for f in files:
                self._offered.add(f)
                nn = nexus_names.parse(f.stem)
                if messagebox.askyesno(APP, f"{nn.name} {nn.version} was downloaded from Nexus.\n\n"
                                            "Install it now?\n\n(No: it stays ready; use Add mod and pick it "
                                            f"from {self.gh_dir} later.)"):
                    self._install_queue = getattr(self, "_install_queue", None) or []
                    self._install_queue.append((f, None, None))
            if getattr(self, "_install_queue", None) and not self.busy:
                self._install_next()
        finally:
            self._prompting = False

    def _start_install(self, mid):
        """Install a mod's downloaded update (no questions; the status bar reports it).
        If something else is installing, it stays queued and the next poll picks it up."""
        f = self.ready.get(mid)
        if self.busy or not f or not f.exists():
            if not self.busy:
                self.auto_install.discard(mid)
            return
        self.auto_install.discard(mid)
        meta = None
        m = self.mgr.st["mods"][mid]
        nx = self._nexus_result(mid) or {}
        if is_github(m):        # the nightly number is the version; the release date is when it was made
            meta = {"version": nx.get("latest", m["version"]), "source_date": nx.get("uploaded", "")}
        self._install_queue = [(f, mid, meta)]
        self._install_next()

    def _recycle(self, f: Path):
        """Send a file to the Recycle Bin (recoverable), not a permanent delete."""
        import ctypes
        from ctypes import wintypes as w

        class SHFILEOPSTRUCTW(ctypes.Structure):
            _fields_ = [("hwnd", w.HWND), ("wFunc", w.UINT), ("pFrom", w.LPCWSTR), ("pTo", w.LPCWSTR),
                        ("fFlags", ctypes.c_ushort), ("fAnyOperationsAborted", w.BOOL),
                        ("hNameMappings", ctypes.c_void_p), ("lpszProgressTitle", w.LPCWSTR)]
        FO_DELETE, FOF_ALLOWUNDO, FOF_NOCONFIRMATION, FOF_SILENT, FOF_NOERRORUI = 3, 0x40, 0x10, 0x4, 0x400
        op = SHFILEOPSTRUCTW(None, FO_DELETE, str(f) + "\0", None,
                             FOF_ALLOWUNDO | FOF_NOCONFIRMATION | FOF_SILENT | FOF_NOERRORUI, False, None, None)
        if ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op)) == 0 and not f.exists():
            ops._log_line(self.cfg["data_dir"], f"Moved downloaded {f.name} to the Recycle Bin")
            return True
        return False

    # ---------- plan dialog + background apply ----------

    def _run_plan(self, plan, confirm=None, then=None, recycle=None, row=None):
        """Apply a plan in the background. No Apply dialog: the status bar reports progress.
        confirm: a yes/no question asked first (only for Remove and Uninstall all)."""
        if not plan.steps and not plan.archive_copy and plan.archive_delete is None \
                and plan.new_state == self.mgr.st:
            if plan.notes:
                messagebox.showinfo(APP, "\n".join(plan.notes))
            return then() if then else None
        if plan.steps and ops.game_running():
            messagebox.showwarning(APP, "Dragon's Dogma 2 is running.\n\nClose the game first: its files "
                                        "(dinput8.dll above all) are locked while it runs.")
            return then() if then else None
        if confirm and not messagebox.askyesno(APP, confirm):
            return then() if then else None
        # Mods that are new or change version get their update status re-checked afterwards.
        old = self.mgr.st["mods"]
        recheck = [k for k, m in plan.new_state["mods"].items()
                   if k not in old or old[k]["version"] != m["version"]]
        self.busy = True
        for b in self.buttons.values():
            b.state(["disabled"])
        self._set_status(f"{plan.title}…")

        if row:
            base = 0.8 if row in self._downloaded_now else 0.0
            self._set_progress(row, "Installing", base)

        def work():
            prog = (lambda d, t: self.events.put(("instprog", (row, d, t)))) if row else None
            try:
                edited = self.mgr.apply(plan, log=lambda line: self.events.put(("log", line)), progress=prog)
                self.events.put(("done", (plan.title, None, then, edited, recycle, recheck, row)))
            except Exception as e:      # noqa: BLE001 - shown to the user
                self.events.put(("done", (plan.title, f"{e}\n\n{traceback.format_exc(limit=3)}",
                                          then, [], None, [], row)))
        threading.Thread(target=work, daemon=True).start()

    def _ours(self, f: Path):
        """Is this a file the manager downloaded itself (data/downloads)?"""
        try:
            return self.gh_dir.resolve() in f.resolve().parents
        except OSError:
            return False

    def _offer_restore(self, edited):
        """After an update replaced files you had edited, offer to put your copies back."""
        back = [(p, saved) for p, saved, managed in edited if managed and saved.exists()]
        if not back:
            return
        names = "\n".join(f"  {p}" for p, _ in back)
        if messagebox.askyesno(
                APP, "You had edited these files, and the new version replaced them:\n\n"
                     f"{names}\n\nPut your edited copies back?\n\n"
                     "Yes: keep your settings (new options added by the update won't be in them)\n"
                     "No: use the new version's files (your copies stay in backups\\edited)"):
            for p, saved in back:
                self.mgr.restore_edited(p, saved)
            self.refresh()

    def _pump(self):
        try:
            while True:
                kind, data = self.events.get_nowait()
                if kind == "log":
                    self._set_status(data.strip())
                elif kind == "verified":
                    self.problems = data
                    self._fill()
                    self._details()
                elif kind == "dlprog":
                    mid, done, total = data
                    if total:
                        self._set_progress(mid, "Downloading", 0.8 * done / total)
                        if mid is None:
                            self._set_status(f"Downloading: {done * 100 // total}%")
                elif kind in ("gh_ready", "nxm_done"):
                    mid, path, err = data
                    self.fetching.discard(mid)
                    if kind == "nxm_done":
                        self.nxm_active = False
                    if err:
                        self.progress.pop(mid, None)
                        self.auto_install.discard(mid)
                        messagebox.showerror(APP, f"Download failed.\n\n{err}")
                    elif path and mid:
                        self.ready[mid] = path
                        self._downloaded_now.add(mid)
                        self._set_progress(mid, "Installing" if mid in self.auto_install else "Downloaded", 0.8)
                        self._set_status(f"Downloaded {path.name}.")
                    elif path:
                        self._set_status(f"Downloaded {path.name}.")   # a new mod: offered by the next poll
                    if mid not in self.auto_install:
                        self.progress.pop(mid, None)
                    self._fill()
                    self._details()
                    if path and mid in self.auto_install:
                        self._start_install(mid)
                    self._next_github()
                elif kind == "appcheck":
                    err = data.get("error", "") if isinstance(data, dict) and "error" in data else ""
                    if err and err != self.app_error:
                        ops._log_line(self.cfg["data_dir"], f"Checking for a new {APP} failed: {err}")
                    self.app_error = err
                    self.app_update, self.app_checked = (None if err else data), True
                    self._paint_app()
                    if self._app_selected():
                        self._details()
                elif kind == "appprog":
                    self.app_progress = data
                    self._paint_app()
                elif kind == "appready":
                    app_dir, err = data
                    if err:
                        self.app_progress = None
                        self._paint_app()
                        self._update_buttons()
                        messagebox.showerror(APP, f"Couldn't update {APP}.\n\n{err}")
                    else:
                        selfupdate.start_swap(app_dir, self.cfg["data_dir"], os.getpid())
                        ops._log_line(self.cfg["data_dir"], f"Updating {APP} to {self.app_update['number']}")
                        self._close()
                        return
                elif kind == "instprog":
                    mid, done, total = data
                    base = 0.8 if mid in self._downloaded_now else 0.0
                    self._set_progress(mid, "Installing", base + (1 - base) * done / total)
                elif kind == "image":
                    mid, path = data
                    if self._selected() == mid and path:
                        self._show_image(path)
                elif kind == "rechecked":
                    self.nexus = nexus.load_cache(self.cfg["data_dir"])
                    self._fill()
                    self._details()
                elif kind == "nexus":
                    self.checking = False
                    if data:
                        messagebox.showerror(APP, f"Nexus update check failed.\n\n{data}")
                    self.nexus = nexus.load_cache(self.cfg["data_dir"])
                    self._fill()
                    self._details()
                    self._set_status(self._summary())
                elif kind == "done":
                    title, err, then, edited, recycle, recheck, row = data
                    self.busy = False
                    if row:
                        self.progress.pop(row, None)
                        self._downloaded_now.discard(row)
                        self.auto_install.discard(row)
                    if err:
                        messagebox.showerror(APP, f"{title} failed part-way.\n\n{err}\n\n"
                                                  "Use Verify to see what's left over.")
                    elif recycle and recycle.exists() and self._ours(recycle):
                        recycle.unlink(missing_ok=True)
                    elif recycle and recycle.exists() and not self._recycle(recycle):
                        messagebox.showwarning(APP, f"Installed, but couldn't move {recycle.name} "
                                                    "to the Recycle Bin. You can delete it yourself.")
                    self.ready = {k: f for k, f in self.ready.items() if f.exists()}
                    self.refresh()
                    if not err:
                        self.after(1500, lambda t=title: self._set_status(f"Done: {t}"))
                        if recheck:
                            self.check_mods(recheck)
                    if title.startswith("Update "):
                        self._offer_restore(edited)
                    if then and not err:
                        then()
        except queue.Empty:
            pass
        self.after(100, self._pump)

    def _set_status(self, text):
        self.status.configure(text=text)

    def _on_error(self, exc, val, tb):
        msg = str(val) if isinstance(val, SystemExit) else "".join(traceback.format_exception(exc, val, tb)[-3:])
        messagebox.showerror(APP, msg)


# ---------- dialogs ----------

def _dialog(parent, title, size=None):
    d = tk.Toplevel(parent, background=BG)
    d.title(title)
    d.transient(parent)
    if size:
        d.geometry(size)
    dark_title_bar(d)
    return d


def _choose(parent, title, prompt, items):
    """items: [(value, label)]. Returns the chosen value or None."""
    d = _dialog(parent, title)
    ttk.Label(d, text=prompt, padding=(14, 12, 14, 8), wraplength=520).pack(anchor="w")
    lb = tk.Listbox(d, height=min(10, len(items)), width=72, activestyle="none", background=FIELD,
                    foreground=FG, selectbackground=SEL, selectforeground=FG, borderwidth=0,
                    highlightthickness=0, font=("Segoe UI", 10))
    for _, label in items:
        lb.insert("end", label)
    lb.pack(fill="both", expand=True, padx=14)
    lb.selection_set(0)
    result = {"v": None}

    def ok(*_):
        if lb.curselection():
            result["v"] = items[lb.curselection()[0]][0]
        d.destroy()
    lb.bind("<Double-1>", ok)
    btns = ttk.Frame(d, padding=14)
    btns.pack(side="bottom", fill="x")
    ttk.Button(btns, text="Cancel", command=d.destroy).pack(side="right")
    ttk.Button(btns, text="OK", command=ok).pack(side="right", padx=(0, 8))
    d.grab_set()
    parent.wait_window(d)
    return result["v"]


def link_dialog(parent, name, url, date):
    """Ask for a Nexus page (or id) or a GitHub repository and, optionally, when the installed
    copy was made. Returns (url, date) or None if cancelled. An empty url unlinks."""
    d = _dialog(parent, "Set update link")
    frm = ttk.Frame(d, padding=(16, 14, 16, 4))
    frm.pack(fill="both", expand=True)
    ttk.Label(frm, text=name, font=("Segoe UI", 12, "bold")).grid(row=0, column=0, columnspan=2, sticky="w")
    ttk.Label(frm, text="Nexus page or mod number, or GitHub repository "
                        "(github.com/owner/name)").grid(row=1, column=0, sticky="w", pady=(12, 2))
    url_var = tk.StringVar(value=url)
    e = ttk.Entry(frm, textvariable=url_var, width=64)
    e.grid(row=2, column=0, columnspan=2, sticky="we")
    ttk.Label(frm, text="Installed copy made on (optional, YYYY-MM-DD)").grid(row=3, column=0, sticky="w", pady=(12, 2))
    date_var = tk.StringVar(value=date)
    ttk.Entry(frm, textvariable=date_var, width=16).grid(row=4, column=0, sticky="w")
    ttk.Label(frm, foreground=MUTED, wraplength=520, justify="left",
              text="A GitHub repository gets updates from its Releases. The date is only needed when "
                   "your version isn't listed (for example a build from somewhere else): updates then "
                   "mean a file uploaded after this date. Leave the link empty to unlink.").grid(row=5, column=0, columnspan=2, sticky="w", pady=(8, 0))
    result = {"v": None}

    def ok(*_):
        result["v"] = (url_var.get().strip(), date_var.get().strip())
        d.destroy()
    btns = ttk.Frame(d, padding=14)
    btns.pack(fill="x")
    ttk.Button(btns, text="Cancel", command=d.destroy).pack(side="right")
    ttk.Button(btns, text="Save", command=ok).pack(side="right", padx=(0, 8))
    d.bind("<Return>", ok)
    d.bind("<Escape>", lambda ev: d.destroy())
    btns.pack_configure(side="bottom")
    e.focus_set()
    d.grab_set()
    parent.wait_window(d)
    return result["v"]


def pick_option(parent, src, lay):
    items = [(o.root, f"{o.info.get('name', o.root)}   [{o.root}]") for o in lay.options]
    return _choose(parent, "Choose an option", f"{src.name} has several install options. Pick one:", items)


def pick_update(parent, src, cands):
    items = [(k, f"Replace {state.display_name(m)} ({m['version'] or '?'})") for k, m in cands]
    items.append(("__new__", "Install as a separate mod"))
    v = _choose(parent, "New version?", f"{src.name} could be an update of:", items)
    return False if v is None else (None if v == "__new__" else v)


def main():
    from . import setup
    cfg = config.load()
    selfupdate.cleanup(cfg["data_dir"])          # leftovers of a self-update, before anything else
    if not config.is_set_up(cfg) and not setup.run():
        return
    App().mainloop()
