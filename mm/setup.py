"""First-run setup: find the game, take over Fluffy's mods (or start fresh), Nexus links and key.

Shown by gui.main() until config.is_set_up() is true. Nothing in the game folder changes until
"Set up" is pressed, and adopting only records what Fluffy installed (plus a safety zip).
"""
import os
import threading
import tkinter as tk
from collections import Counter
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from . import adopt, config, detect, nexus, nxm, ops

APP = "Cranky ModManager"


def run() -> bool:
    """Show the setup window. True once setup finished, False if it was closed."""
    w = SetupWindow()
    w.mainloop()
    return w.done


class SetupWindow(tk.Tk):
    def __init__(self):
        super().__init__()
        from . import gui
        self.gui = gui
        self.done = False
        self.busy = False
        self.report = None              # adopt.Report from the last scan
        self.report_for = None          # (game, fluffy) it was made for
        self.cfg = config.load()
        self.title(f"{APP}: setup")
        self.geometry("760x780")
        self.minsize(640, 600)
        gui.set_icon(self)
        gui.apply_dark_theme(self)
        gui.dark_title_bar(self)

        bar = ttk.Frame(self, padding=14)
        bar.pack(side="bottom", fill="x")
        self.status = ttk.Label(bar, text="", foreground=gui.MUTED)
        self.status.pack(side="left")
        ttk.Button(bar, text="Cancel", command=self.destroy).pack(side="right")
        self.go_btn = ttk.Button(bar, text="Set up", command=self.go)
        self.go_btn.pack(side="right", padx=(0, 8))

        b = ttk.Frame(self, padding=(18, 12, 18, 0))
        b.pack(fill="both", expand=True)
        b.columnconfigure(1, weight=1)
        self.body = b
        r = 0
        ttk.Label(b, text=f"Welcome to {APP}", font=("Segoe UI", 14, "bold")).grid(
            row=r, column=0, columnspan=3, sticky="w"); r += 1
        r = self._hint(r, "A few questions before the first start. Nothing in your game folder changes "
                          "until you press Set up.")

        # --- game ---
        r = self._heading(r, "Dragon's Dogma 2 folder")
        game = self.cfg["game_dir"] if detect.is_game_dir(self.cfg["game_dir"]) else detect.find_game()
        self.game_var = tk.StringVar(value=str(game or ""))
        r = self._folder_row(r, "Game folder", self.game_var)
        self.game_status = ttk.Label(b, text="")
        self.game_status.grid(row=r, column=0, columnspan=3, sticky="w"); r += 1

        # --- Fluffy ---
        r = self._heading(r, "Mods you already have")
        fl = detect.fluffy_game_dir(self.cfg["fluffy_game_dir"]) or detect.find_fluffy(game)
        self.mode = tk.StringVar(value="adopt" if fl else "fresh")
        ttk.Radiobutton(b, text="Take over the mods Fluffy Mod Manager installed (recommended if you used Fluffy)",
                        variable=self.mode, value="adopt", command=self._mode_changed).grid(
            row=r, column=0, columnspan=3, sticky="w"); r += 1
        self.fluffy_var = tk.StringVar(value=str(fl or ""))
        r = self._folder_row(r, "Fluffy folder", self.fluffy_var, indent=True)
        self.scan_btn = ttk.Button(b, text="Check Fluffy's mods", command=self.scan)
        self.scan_btn.grid(row=r, column=1, sticky="w", padx=(8, 0), pady=(2, 4)); r += 1
        self.scan_text = tk.Text(b, height=9, wrap="word")
        gui.dark_text(self.scan_text, padx=8, pady=6, font=("Segoe UI", 9))
        self.scan_text.grid(row=r, column=0, columnspan=3, sticky="nsew", pady=(2, 6))
        b.rowconfigure(r, weight=1); r += 1
        ttk.Radiobutton(b, text="Start fresh: I didn't use Fluffy, or I'll reinstall my mods here",
                        variable=self.mode, value="fresh", command=self._mode_changed).grid(
            row=r, column=0, columnspan=3, sticky="w"); r += 1
        r = self._hint(r, "Starting fresh leaves whatever is in the game folder alone. If Fluffy installed "
                          "mods, uninstall them in Fluffy first, or the manager will treat Fluffy's files "
                          "as the game's own.")

        # --- Nexus ---
        r = self._heading(r, "Nexus Mods")
        prev = nxm.read_command()
        other = "" if not prev or nxm.is_ours(prev) else self._exe_name(prev)
        self.links_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(b, text='Handle Nexus "Mod Manager Download" links for Dragon\'s Dogma 2',
                        variable=self.links_var).grid(row=r, column=0, columnspan=3, sticky="w"); r += 1
        r = self._hint(r, (f"Links for other games keep going to {other}. " if other else "")
                       + "You can change this later in Settings.")
        row = ttk.Frame(b)
        row.grid(row=r, column=0, columnspan=3, sticky="w", pady=(8, 0)); r += 1
        ttk.Button(row, text="Paste API key from clipboard", command=self.paste_key).pack(side="left")
        self.key_status = ttk.Label(row, text="", padding=(10, 0))
        self.key_status.pack(side="left")
        r = self._hint(r, "Needed for update checks and downloads. Get it on nexusmods.com: Site preferences "
                          "> API Keys > Personal API Key. A free account works. You can add it later in Settings.")
        self._show_key()

        self.game_var.trace_add("write", lambda *_: self._changed())
        self.fluffy_var.trace_add("write", lambda *_: self._changed())
        self._changed()
        if fl and detect.is_game_dir(game):
            self.after(300, self.scan)

    # ---------- layout helpers ----------

    def _heading(self, r, text):
        ttk.Label(self.body, text=text, font=("Segoe UI", 11, "bold")).grid(
            row=r, column=0, columnspan=3, sticky="w", pady=(14, 4))
        return r + 1

    def _hint(self, r, text):
        ttk.Label(self.body, text=text, foreground=self.gui.MUTED, wraplength=700, justify="left",
                  font=("Segoe UI", 9)).grid(row=r, column=0, columnspan=3, sticky="w", pady=(2, 0))
        return r + 1

    def _folder_row(self, r, label, var, indent=False):
        ttk.Label(self.body, text=label).grid(row=r, column=0, sticky="w", pady=4, padx=(22 if indent else 0, 0))
        ttk.Entry(self.body, textvariable=var).grid(row=r, column=1, sticky="we", padx=8)

        def browse():
            p = filedialog.askdirectory(parent=self, initialdir=var.get() or str(Path.home()))
            if p:
                var.set(str(Path(p)))
        ttk.Button(self.body, text="Browse…", command=browse).grid(row=r, column=2, sticky="e")
        return r + 1

    @staticmethod
    def _exe_name(cmd):
        first = cmd.split('"')[1] if cmd.startswith('"') else cmd.split()[0]
        return Path(first).stem or first

    def _write(self, text, color=None):
        t = self.scan_text
        t.configure(state="normal")
        t.delete("1.0", "end")
        t.insert("end", text)
        t.configure(state="disabled", foreground=color or self.gui.FG)

    # ---------- state ----------

    def _game(self):
        p = Path(self.game_var.get().strip()) if self.game_var.get().strip() else None
        return p if detect.is_game_dir(p) else None

    def _fluffy(self):
        return detect.fluffy_game_dir(self.fluffy_var.get().strip() or None)

    def _changed(self):
        g = self._game()
        self.game_status.configure(
            text="✔ Found DD2.exe" if g else "✖ Pick the folder that holds DD2.exe",
            foreground=self.gui.GREEN if g else self.gui.RED)
        self._mode_changed()

    def _mode_changed(self):
        adopting = self.mode.get() == "adopt"
        ok = adopting and self._fluffy() is not None and self._game() is not None
        self.scan_btn.state(["!disabled"] if ok and not self.busy else ["disabled"])
        if not adopting:
            self._write("")
        elif self.report and self.report_for == (self._game(), self._fluffy()):
            self._write(self._summary(self.report))
        elif not self.fluffy_var.get().strip():
            self._write("Fluffy wasn't found. Browse to its folder (the one with Modmanager.exe).",
                        self.gui.ORANGE)
        elif not self._fluffy():
            self._write("That folder isn't Fluffy's: there's no Games\\DragonsDogma2\\installed.ini in it.",
                        self.gui.RED)
        else:
            self._write("Press \"Check Fluffy's mods\" to see what will be taken over.", self.gui.MUTED)

    def _cfg_for(self, game, fluffy):
        cfg = dict(self.cfg)
        cfg.update(game_dir=game, fluffy_game_dir=fluffy, fluffy_mods_dir=fluffy / "Mods",
                   fluffy_installed_ini=fluffy / "installed.ini")
        return cfg

    # ---------- scan ----------

    def scan(self):
        game, fluffy = self._game(), self._fluffy()
        if not game or not fluffy or self.busy:
            return
        self.busy = True
        self.scan_btn.state(["disabled"])
        self._write("Reading Fluffy's list and checking every installed file…", self.gui.MUTED)

        def work():
            try:
                rep = adopt.build(self._cfg_for(game, fluffy))
                self.after(0, lambda: self._scanned(rep, game, fluffy))
            except Exception as e:  # noqa: BLE001
                msg = f"Couldn't read Fluffy's mods: {e}"
                self.after(0, lambda: self._scanned(None, game, fluffy, msg))
        threading.Thread(target=work, daemon=True).start()

    def _scanned(self, rep, game, fluffy, err=None):
        self.busy = False
        self.report, self.report_for = rep, (game, fluffy)
        self._mode_changed()
        if err:
            self._write(err, self.gui.RED)

    @staticmethod
    def _summary(rep):
        n = len(rep.mods)
        if not n:
            return "Fluffy has no mods installed for Dragon's Dogma 2. Nothing to take over."
        took = [m for m in rep.mods if m.archive]
        lost = [m for m in rep.mods if not m.archive]
        status = Counter(fc.status for m in took for fc in m.files)
        lines = [f"{n} mods installed by Fluffy. {len(took)} will be taken over "
                 f"({sum(len(m.files) for m in took)} files)."]
        if status.get("changed"):
            lines.append(f"{status['changed']} file(s) differ from the mod's archive (settings you edited?). "
                         "They're kept, and offered back after a mod update.")
        if status.get("missing"):
            lines.append(f"{status['missing']} file(s) Fluffy listed are no longer in the game folder.")
        if lost:
            lines.append("")
            lines.append(f"Not taken over ({len(lost)}): their archive is gone from Fluffy's Mods folder. "
                         "Their files stay in the game as they are; reinstall them here to manage them.")
            lines += [f"  • {m.name}" for m in lost]
        lines.append("")
        lines.append("Mods: " + ", ".join(sorted(m.name for m in took)))
        return "\n".join(lines)

    # ---------- Nexus key ----------

    def _show_key(self):
        if nexus.has_key():
            self.key_status.configure(text="✔ A key is saved", foreground=self.gui.GREEN)
        else:
            self.key_status.configure(text="No key yet", foreground=self.gui.MUTED)

    def paste_key(self):
        try:
            key = nexus.clean_key(self.clipboard_get())
        except tk.TclError:
            key = ""
        if len(key) < 20:
            messagebox.showinfo(APP, "The clipboard doesn't hold an API key. Copy it on nexusmods.com, "
                                     "then press Paste.", parent=self)
            return
        self.key_status.configure(text="Checking with Nexus…", foreground=self.gui.MUTED)

        def work():
            try:
                who = nexus.validate(key)
                nexus.save_key(key)
                msg, color, ok = f"✔ Saved: signed in as {who.get('name', '?')}", self.gui.GREEN, True
            except nexus.NexusError as e:
                msg, color, ok = f"Not saved: {e}", self.gui.RED, False
            self.after(0, lambda: self._key_done(msg, color, ok))
        threading.Thread(target=work, daemon=True).start()

    def _key_done(self, msg, color, ok):
        self.key_status.configure(text=msg, foreground=color)
        if ok:
            try:
                self.clipboard_clear()           # don't leave the key in the clipboard
            except tk.TclError:
                pass

    # ---------- go ----------

    def go(self):
        if self.busy:
            return
        game = self._game()
        if not game:
            messagebox.showerror(APP, "Pick the Dragon's Dogma 2 folder (the one with DD2.exe) first.", parent=self)
            return
        if ops.game_running():
            messagebox.showerror(APP, "Dragon's Dogma 2 is running. Close the game first.", parent=self)
            return
        adopting = self.mode.get() == "adopt"
        fluffy = self._fluffy() if adopting else None
        if adopting:
            if not fluffy:
                messagebox.showerror(APP, "Pick Fluffy's folder, or choose Start fresh.", parent=self)
                return
            if ops.game_running("Modmanager.exe"):
                messagebox.showerror(APP, "Fluffy Mod Manager is open. Close it first.", parent=self)
                return
            if not (self.report and self.report_for == (game, fluffy)):
                self.scan()
                return
            if not messagebox.askyesno(APP, "Take over Fluffy's mods now?\n\nA safety copy of your mod folders "
                                            "is made first. Afterwards, don't use Fluffy for Dragon's Dogma 2: "
                                            f"{APP} looks after these mods from now on.", parent=self):
                return
        else:
            fl_found = self._fluffy()
            if fl_found and not messagebox.askyesno(
                    APP, "Fluffy is installed. Start fresh anyway?\n\nIf Fluffy still has mods installed, "
                         "uninstall them in Fluffy first.", parent=self):
                return

        self.busy = True
        self.go_btn.state(["disabled"])
        self.scan_btn.state(["disabled"])
        links = self.links_var.get()
        cfg = self._cfg_for(game, fluffy) if fluffy else dict(self.cfg, game_dir=game)
        report = self.report

        def say(text):
            self.after(0, lambda: self.status.configure(text=text))

        def work():
            try:
                config.save({"game_dir": game, "fluffy_game_dir": fluffy}, setup=True)
                cfg.update(config.load())          # derived paths from the saved file
                if adopting:
                    st, backup, _ = adopt.execute(cfg, report, progress=say)
                    done = f"Took over {len(st['mods'])} mods. Safety copy: {backup.name}"
                else:
                    adopt.start_fresh(cfg)
                    done = "Ready."
                if links:
                    data = cfg["data_dir"]
                    nxm.register(config.ROOT / "nxm_handler.pyw", data)
                    (data / "nxm-enabled").write_text("on", encoding="ascii")
                self.after(0, lambda: self._finished(done))
            except Exception as e:  # noqa: BLE001
                msg = f"Setup failed: {e}"
                self.after(0, lambda: self._failed(msg))
        threading.Thread(target=work, daemon=True).start()

    def _finished(self, text):
        self.done = True
        messagebox.showinfo(APP, text, parent=self)
        self.destroy()

    def _failed(self, text):
        self.busy = False
        self.go_btn.state(["!disabled"])
        self._mode_changed()
        self.status.configure(text="")
        messagebox.showerror(APP, text, parent=self)


if __name__ == "__main__":       # python -m mm.setup
    os.chdir(config.ROOT)
    run()
