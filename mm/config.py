"""Settings. Defaults below; anything changed in the Settings window (or by hand) is stored in
ModManager/config.json. The MM_CONFIG environment variable points at another json file
(the tests do this)."""
import json
import os
import sys
from pathlib import Path

# Built as "Cranky ModManager.exe" (PyInstaller), or run from source with Python.
FROZEN = bool(getattr(sys, "frozen", False))
EXE_NAME = "Cranky ModManager.exe"
# The Cranky ModManager folder: where the exe (or the source) is. data\ and config.json live here.
ROOT = Path(sys.executable).resolve().parent if FROZEN else Path(__file__).resolve().parent.parent
# Bundled files (the icon): inside _internal in the exe, assets\ next to the source.
ASSETS = Path(getattr(sys, "_MEIPASS", ROOT)) / "assets"
ICON = ASSETS / "cranky.ico"

# Empty folders are None after load(). game_dir and fluffy_game_dir are filled in by the
# first-run setup; dev_dir is only for people who make their own mods.
DEFAULTS = {
    "game_dir": "",                         # Dragon's Dogma 2 folder (holds DD2.exe)
    "fluffy_game_dir": "",                  # Fluffy's Games\DragonsDogma2, if mods came from Fluffy
    "dev_dir": "",                          # folders here with a modinfo.ini are your own mods
    "data_dir": str(ROOT / "data"),         # state.json, library\, backups\
    "downloads_dir": str(Path.home() / "Downloads"),   # watched for downloaded updates
    "nexus_game": "dragonsdogma2",
    "steam_appid": 2054970,
    "check_on_launch": True,                # check Nexus/GitHub for updates when the window opens
}

# What the Settings window may change (the rest is fixed or derived).
EDITABLE = ("downloads_dir", "dev_dir", "check_on_launch")
# ... and what the first-run setup may also set (before anything is installed).
SETUP = EDITABLE + ("game_dir", "fluffy_game_dir")


def config_file(path=None) -> Path:
    return Path(path or os.environ.get("MM_CONFIG") or ROOT / "config.json")


def load(path=None):
    cfg = dict(DEFAULTS)
    f = config_file(path)
    if f.exists():
        cfg.update(json.loads(f.read_text(encoding="utf-8")))
    cfg = {k: ((Path(v) if v else None) if k.endswith("_dir") else v) for k, v in cfg.items()}
    fl = cfg["fluffy_game_dir"]
    cfg["fluffy_mods_dir"] = fl / "Mods" if fl else None
    cfg["fluffy_installed_ini"] = fl / "installed.ini" if fl else None
    cfg["state_file"] = cfg["data_dir"] / "state.json"
    cfg["library_dir"] = cfg["data_dir"] / "library"
    cfg["backup_dir"] = cfg["data_dir"] / "backups"
    return cfg


def is_set_up(cfg) -> bool:
    """True once the game folder is known and there's a state (adopted or started fresh)."""
    return bool(cfg["game_dir"]) and cfg["state_file"].exists()


def save(changes: dict, path=None, setup=False):
    """Store changed settings in config.json, keeping whatever else is there."""
    f = config_file(path)
    current = json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}
    for k, v in changes.items():
        if k not in (SETUP if setup else EDITABLE):
            raise ValueError(f"{k} can't be changed here")
        current[k] = str(v) if isinstance(v, Path) else ("" if v is None else v)
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(current, indent=1), encoding="utf-8")
    os.replace(tmp, f)
