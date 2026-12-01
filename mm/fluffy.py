"""Read Fluffy Mod Manager's installed.ini.

Format (ASCII, CRLF):
    GameInstallService=Steam
    GameInstallPath=...
    [<section>]            usually the archive's base name, or the folder that held modinfo.ini
    ModID_v1=...
    ShortModID_v1=...
    ModName=...
    installtype=normal
    file=reframework/autorun/x.lua     (repeated; '/' or '\\' separators)
"""
from dataclasses import dataclass, field
from pathlib import Path

from .paths import norm


@dataclass
class FluffyMod:
    section: str
    name: str = ""
    install_type: str = ""
    extra: dict = field(default_factory=dict)
    files: list = field(default_factory=list)   # normalised game-relative paths, in file order


def read_installed(path: Path):
    header, mods, cur = {}, [], None
    for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw.strip()
        if not line or line.startswith(";"):
            continue
        if line.startswith("[") and line.endswith("]"):
            cur = FluffyMod(section=line[1:-1])
            mods.append(cur)
            continue
        k, sep, v = line.partition("=")
        if not sep:
            continue
        if cur is None:
            header[k] = v
        elif k == "file":
            cur.files.append(norm(v))
        elif k == "ModName":
            cur.name = v
        elif k == "installtype":
            cur.install_type = v
        else:
            cur.extra[k] = v
    return header, mods
