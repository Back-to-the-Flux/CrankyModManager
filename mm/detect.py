"""Find the game and Fluffy Mod Manager on a new PC (first-run setup)."""
import os
import re
import string
import winreg
from pathlib import Path

APPID = 2054970
GAME_EXE = "DD2.exe"
FLUFFY_GAME = Path("Games") / "DragonsDogma2"


def is_game_dir(p) -> bool:
    return bool(p) and (Path(p) / GAME_EXE).is_file()


def steam_roots():
    out = []
    for hive, sub, name in ((winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam", "SteamPath"),
                            (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Valve\Steam", "InstallPath"),
                            (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Valve\Steam", "InstallPath")):
        try:
            with winreg.OpenKey(hive, sub) as k:
                s = str(Path(winreg.QueryValueEx(k, name)[0]))
                out.append(Path(s[:1].upper() + s[1:]))      # Steam stores "d:/steam"
        except OSError:
            pass
    out.append(Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "Steam")
    seen, uniq = set(), []
    for p in out:
        k = str(p).lower().replace("/", "\\")
        if k not in seen and p.exists():
            seen.add(k)
            uniq.append(p)
    return uniq


def steam_libraries(roots=None):
    libs = []
    for root in roots if roots is not None else steam_roots():
        libs.append(root)
        vdf = root / "steamapps" / "libraryfolders.vdf"
        if vdf.exists():
            text = vdf.read_text(encoding="utf-8", errors="replace")
            for m in re.finditer(r'"path"\s+"([^"]+)"', text):
                libs.append(Path(m.group(1).replace("\\\\", "\\")))
    seen, uniq = set(), []
    for p in libs:
        k = str(p).lower().replace("/", "\\").rstrip("\\")
        if k not in seen:
            seen.add(k)
            uniq.append(p)
    return uniq


def find_game(roots=None):
    """The Dragon's Dogma 2 folder from Steam's library list, or None."""
    for lib in steam_libraries(roots):
        acf = lib / "steamapps" / f"appmanifest_{APPID}.acf"
        if acf.exists():
            m = re.search(r'"installdir"\s+"([^"]+)"', acf.read_text(encoding="utf-8", errors="replace"))
            if m:
                p = lib / "steamapps" / "common" / m.group(1)
                if is_game_dir(p):
                    return p
        p = lib / "steamapps" / "common" / "Dragons Dogma 2"
        if is_game_dir(p):
            return p
    return None


def fluffy_game_dir(fluffy_dir) -> Path | None:
    """Accepts Fluffy's own folder (with Modmanager.exe) or its Games\\DragonsDogma2 folder."""
    if not fluffy_dir:
        return None
    p = Path(fluffy_dir)
    for cand in (p, p / FLUFFY_GAME):
        if (cand / "installed.ini").is_file():
            return cand
    return None


def find_fluffy(game_dir=None):
    """Fluffy's Games\\DragonsDogma2 folder, looking in the usual places (2 levels deep). None if
    not found. Fluffy writes nothing pointing back to itself, so this is a search."""
    starts = []
    if game_dir:
        g = Path(game_dir)
        starts += [g, *list(g.parents)[:3]]
    home = Path.home()
    starts += [home / "Desktop", home / "Downloads", home / "Documents", home,
               Path(os.environ.get("ProgramFiles", r"C:\Program Files")),
               Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"))]
    starts += [Path(f"{d}:\\") for d in string.ascii_uppercase if Path(f"{d}:\\").exists()]
    seen = set()
    for s in starts:
        for d in _walk(s, 2):
            k = str(d).lower()
            if k in seen:
                continue
            seen.add(k)
            hit = fluffy_game_dir(d) if (d / "Modmanager.exe").exists() or (d / "Games").is_dir() else None
            if hit:
                return hit
    return None


def _walk(root: Path, depth: int):
    yield root
    if depth <= 0:
        return
    try:
        subs = [p for p in root.iterdir() if p.is_dir() and not p.name.startswith(("$", "."))
                and p.name.lower() not in ("windows", "appdata", "node_modules", "steamapps")]
    except OSError:
        return
    for p in subs:
        yield from _walk(p, depth - 1)
