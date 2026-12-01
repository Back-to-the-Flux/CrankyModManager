"""Your mod projects in the dev folder (C:\\ModDev\\DD2\\<Mod> with a modinfo.ini).

Projects you've released and installed through the manager are ordinary Local Mods. The
rest are put into the game by deploy.ps1, so the manager only shows them (Development
section) and reports whether the game copy matches your source. It never writes them.
"""
import hashlib
from dataclasses import dataclass, field
from pathlib import Path

from . import archive
from .paths import norm

SKIP = {"modinfo.ini"}


@dataclass
class Project:
    folder: Path
    name: str
    version: str = ""
    author: str = ""
    description: str = ""
    screenshot: Path = None
    files: list = field(default_factory=list)      # [(game path, source Path, state)] state: same|differs|missing
    status: str = ""                               # Deployed | Out of date | Not deployed

    @property
    def key(self):
        return "dev:" + self.folder.name


def _hash(p: Path):
    h = hashlib.sha1()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.digest()


def released_folders(st):
    """Project folder names that have a release installed through the manager."""
    out = set()
    for m in (st or {}).get("mods", {}).values():
        if m.get("own"):
            stem = Path(m["archive"]).stem.lower()
            out.add(stem.split("-")[0])
    return out


def projects(cfg, st):
    dev_dir, game = cfg["dev_dir"], cfg["game_dir"]
    released = released_folders(st)
    out = []
    if not dev_dir or not dev_dir.is_dir():
        return out
    for d in sorted(p for p in dev_dir.iterdir() if p.is_dir()):
        mi = d / "modinfo.ini"
        if not mi.exists() or d.name.lower() in released:
            continue
        info = archive.parse_modinfo(mi.read_text(encoding="utf-8", errors="replace"))
        pr = Project(d, info.get("name") or d.name, info.get("version", ""), info.get("author", ""),
                     info.get("description", ""))
        if info.get("screenshot") and (d / info["screenshot"]).exists():
            pr.screenshot = d / info["screenshot"]
        for f in sorted(d.rglob("*")):
            if not f.is_file() or f.name.lower() in SKIP or f == pr.screenshot:
                continue
            gp = norm(str(f.relative_to(d)))
            target = game / gp
            if not target.exists():
                s = "missing"
            else:
                s = "same" if target.stat().st_size == f.stat().st_size and _hash(target) == _hash(f) else "differs"
            pr.files.append((gp, f, s))
        states = {s for _, _, s in pr.files}
        if not pr.files or states == {"missing"}:
            pr.status = "Not deployed"
        elif states == {"same"}:
            pr.status = "Deployed"
        else:
            pr.status = "Out of date"
        out.append(pr)
    return out
