"""Settings window: Nexus API key, Nexus download links, watched folders, update checks."""
import os
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from . import config, nexus, nxm


def open_settings(app):
    from . import gui                      # late import: gui imports this module
    d = gui._dialog(app, "Settings", "700x760")
    d.minsize(560, 520)
    S = SettingsWindow(app, d, gui)
    d.grab_set()
    app.wait_window(d)
    return S.saved


class SettingsWindow:
    def __init__(self, app, d, gui):
        self.app, self.d, self.gui = app, d, gui
        self.cfg = app.cfg
        self.saved = False
        data = self.cfg["data_dir"]

        btns = ttk.Frame(d, padding=14)
        btns.pack(side="bottom", fill="x")
        ttk.Button(btns, text="Cancel", command=d.destroy).pack(side="right")
        ttk.Button(btns, text="Save", command=self.save).pack(side="right", padx=(0, 8))
        d.bind("<Escape>", lambda e: d.destroy())

        body = ttk.Frame(d, padding=(18, 8, 18, 0))
        body.pack(fill="both", expand=True)
        body.columnconfigure(1, weight=1)
        r = 0

        # --- Nexus account ---
        r = self._heading(body, r, "Nexus account")
        self.key_status = ttk.Label(body, text="Checking…", foreground=gui.MUTED, wraplength=600, justify="left")
        self.key_status.grid(row=r, column=0, columnspan=3, sticky="w"); r += 1
        row = ttk.Frame(body)
        row.grid(row=r, column=0, columnspan=3, sticky="w", pady=(6, 0)); r += 1
        ttk.Button(row, text="Paste new key from clipboard", command=self.paste_key).pack(side="left")
        self.remove_btn = ttk.Button(row, text="Remove key", command=self.remove_key)
        self.remove_btn.pack(side="left", padx=(8, 0))
        r = self._hint(body, r, "Get your key on nexusmods.com: Site preferences > API Keys > Personal API Key. "
                                "Copy it, then press Paste. It's checked with Nexus before it's saved, and "
                                "kept encrypted for your Windows user.")

        # --- Nexus download links ---
        r = self._heading(body, r, "Nexus download links")
        self.links_var = tk.BooleanVar(value=nxm.is_ours(nxm.read_command() or ""))
        ttk.Checkbutton(body, text='Handle Nexus "Mod Manager Download" links',
                        variable=self.links_var).grid(row=r, column=0, columnspan=3, sticky="w"); r += 1
        prev = nxm.previous(data)
        r = self._hint(body, r, "On: Update downloads and installs in one go. Links for other games are passed "
                                f"to {self._exe_name(prev) or 'nothing (no other program was registered)'}.  "
                                "Off: links go back to that program, and Update opens the manual download page.")

        # --- Folders ---
        r = self._heading(body, r, "Folders")
        self.downloads_var = tk.StringVar(value=str(self.cfg["downloads_dir"] or ""))
        self.dev_var = tk.StringVar(value=str(self.cfg["dev_dir"] or ""))
        r = self._folder_row(body, r, "Downloads to watch", self.downloads_var)
        r = self._folder_row(body, r, "Development projects", self.dev_var)
        r = self._hint(body, r, "Only if you make your own mods: folders in it with a modinfo.ini show "
                                "under Development. Leave it empty otherwise.")
        ttk.Label(body, text="Game folder").grid(row=r, column=0, sticky="w", pady=4)
        ttk.Label(body, text=str(self.cfg["game_dir"]), foreground=gui.MUTED).grid(row=r, column=1, sticky="w", padx=8)
        ttk.Button(body, text="Open", command=lambda: os.startfile(self.cfg["game_dir"])).grid(row=r, column=2, sticky="e")
        r += 1
        r = self._hint(body, r, "The game folder can't be changed here: everything the manager installed is "
                                "recorded against it.")

        # --- Updates ---
        r = self._heading(body, r, "Updates")
        self.launch_var = tk.BooleanVar(value=bool(self.cfg.get("check_on_launch", True)))
        ttk.Checkbutton(body, text="Check Nexus and GitHub for updates when Cranky ModManager opens",
                        variable=self.launch_var).grid(row=r, column=0, columnspan=3, sticky="w"); r += 1

        # --- Manager data ---
        r = self._heading(body, r, "Manager data")
        ttk.Label(body, text="Library, backups, log").grid(row=r, column=0, sticky="w", pady=4)
        ttk.Label(body, text=str(data), foreground=gui.MUTED).grid(row=r, column=1, sticky="w", padx=8)
        ttk.Button(body, text="Open", command=lambda: os.startfile(data)).grid(row=r, column=2, sticky="e")
        r += 1

        # --- All mods ---
        r = self._heading(body, r, "All mods")
        again = app._can_reinstall()
        row = ttk.Frame(body)
        row.grid(row=r, column=0, columnspan=3, sticky="w"); r += 1
        b = ttk.Button(row, text="Reinstall all mods" if again else "Uninstall all mods", command=self.uninstall_all)
        b.pack(side="left")
        if not app.can_uninstall_all() or app.busy:
            b.state(["disabled"])
        r = self._hint(body, r, ("Puts back the mods Uninstall all took out, with your edited settings."
                                 if again else
                                 "Takes every mod out of the game, for a vanilla game or to test without "
                                 "mods. They stay in the library, and this button then puts the same ones back.")
                       + " Settings closes first; changes not saved yet are dropped.")

        self._check_key()

    def uninstall_all(self):
        self.d.destroy()                                   # out of the way of the yes/no and progress
        self.app.after(100, self.app.uninstall_all)

    # ---------- layout helpers ----------

    def _heading(self, body, r, text):
        ttk.Label(body, text=text, font=("Segoe UI", 11, "bold")).grid(
            row=r, column=0, columnspan=3, sticky="w", pady=(14 if r else 4, 4))
        return r + 1

    def _hint(self, body, r, text):
        ttk.Label(body, text=text, foreground=self.gui.MUTED, wraplength=640, justify="left",
                  font=("Segoe UI", 9)).grid(row=r, column=0, columnspan=3, sticky="w", pady=(4, 0))
        return r + 1

    def _folder_row(self, body, r, label, var):
        ttk.Label(body, text=label).grid(row=r, column=0, sticky="w", pady=4)
        ttk.Entry(body, textvariable=var).grid(row=r, column=1, sticky="we", padx=8)

        def browse():
            p = filedialog.askdirectory(parent=self.d, initialdir=var.get() or str(Path.home()))
            if p:
                var.set(str(Path(p)))
        ttk.Button(body, text="Browse…", command=browse).grid(row=r, column=2, sticky="e")
        return r + 1

    @staticmethod
    def _exe_name(cmd):
        if not cmd:
            return ""
        first = cmd.split('"')[1] if cmd.startswith('"') else cmd.split()[0]
        return Path(first).stem or first

    # ---------- API key ----------

    def _set_key_status(self, text, color):
        if self.d.winfo_exists():
            self.key_status.configure(text=text, foreground=color)
            self.remove_btn.state(["!disabled"] if nexus.KEY_FILE.exists() else ["disabled"])

    def _check_key(self):
        if not nexus.has_key():
            self._set_key_status("No API key saved. Update checks and Nexus downloads need one.", self.gui.ORANGE)
            return

        def work():
            try:
                who = nexus.validate()
                kind = "Premium" if who.get("is_premium") else "free"
                msg, color = f"Key works: signed in as {who.get('name', '?')} ({kind} account).", self.gui.GREEN
            except nexus.NexusError as e:
                msg, color = f"The saved key doesn't work: {e}", self.gui.RED
            self.d.after(0, lambda: self._set_key_status(msg, color))
        threading.Thread(target=work, daemon=True).start()

    def paste_key(self):
        try:
            key = nexus.clean_key(self.d.clipboard_get())
        except tk.TclError:
            key = ""
        if len(key) < 20:
            messagebox.showinfo("Settings", "The clipboard doesn't hold an API key. Copy it on nexusmods.com "
                                            "(Site preferences > API Keys), then press Paste.", parent=self.d)
            return
        self._set_key_status("Checking the new key with Nexus…", self.gui.MUTED)

        def work():
            try:
                who = nexus.validate(key)
                nexus.save_key(key)
                msg = f"New key saved: signed in as {who.get('name', '?')}."
                self.d.after(0, lambda: (self._set_key_status(msg, self.gui.GREEN), self._clear_clipboard()))
            except nexus.NexusError as e:
                err = f"Not saved: {e}"
                self.d.after(0, lambda: self._set_key_status(err, self.gui.RED))
        threading.Thread(target=work, daemon=True).start()

    def _clear_clipboard(self):
        try:
            self.d.clipboard_clear()          # don't leave the key sitting in the clipboard
        except tk.TclError:
            pass

    def remove_key(self):
        if messagebox.askyesno("Settings", "Remove the saved Nexus API key?\n\nUpdate checks and Nexus "
                                           "downloads stop working until you add one again.", parent=self.d):
            nexus.remove_key()
            self._set_key_status("No API key saved.", self.gui.ORANGE)

    # ---------- save ----------

    def save(self):
        changes = {}
        for key, var in (("downloads_dir", self.downloads_var), ("dev_dir", self.dev_var)):
            text = var.get().strip()
            if not text and key == "dev_dir":
                if self.cfg[key]:
                    changes[key] = None
                continue
            p = Path(text)
            if not text or not p.is_dir():
                messagebox.showerror("Settings", f"This folder doesn't exist:\n{text or '(empty)'}", parent=self.d)
                return
            if p != self.cfg[key]:
                changes[key] = p
        if self.launch_var.get() != bool(self.cfg.get("check_on_launch", True)):
            changes["check_on_launch"] = self.launch_var.get()
        if changes:
            config.save(changes)

        data = self.cfg["data_dir"]
        want = self.links_var.get()
        if want != nxm.is_ours(nxm.read_command() or ""):
            handler = config.ROOT / "nxm_handler.pyw"
            if want:
                nxm.register(handler, data)
                (data / "nxm-enabled").write_text("on", encoding="ascii")
            else:
                (data / "nxm-enabled").unlink(missing_ok=True)
                nxm.unregister(data)
        self.saved = True
        self.d.destroy()
