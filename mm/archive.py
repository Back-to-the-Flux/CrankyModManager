"""Work out what an archive installs, the way Fluffy does it.

An archive holds one or more install roots:
  * every folder that contains a modinfo.ini is a root (several = install options);
  * with no modinfo.ini, the root is the parent of the shallowest 'reframework'/'natives'
    folder or .pak file, else the archive root.
Everything under a root goes to the same relative path in the game folder, except
modinfo.ini, its screenshot, and .txt files directly in the root (Fluffy skips readmes). Loose .pak files go to pak_mods/ as x####-<Name>.pak,
numbered in install order; until a number is assigned they're keyed as 'pak:<name>'.
"""
import zipfile
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

from .paths import norm, key

GAME_ROOT_DIRS = {"reframework", "natives"}


@dataclass
class ArchiveFile:
    game_path: str      # where it goes, game-relative ('pak:<name>.pak' for paks)
    entry: str          # name inside the archive
    crc: int
    size: int


@dataclass
class InstallOption:
    root: str                       # folder inside the archive ('' = archive root)
    info: dict = field(default_factory=dict)       # modinfo.ini key/values
    files: dict = field(default_factory=dict)      # key(game_path) -> ArchiveFile


@dataclass
class ArchiveLayout:
    path: Path
    options: list = field(default_factory=list)
    error: str = ""

    @property
    def single(self):
        return self.options[0] if len(self.options) == 1 else None


CONVERTIBLE = (".7z", ".rar")


def prepare(src: Path, work_dir: Path) -> Path:
    """Return a .zip for src. .7z and .rar are unpacked with Windows' built-in tar
    (libarchive) and repacked as a zip with the same name in work_dir.

    tar refuses absolute paths and '..' entries by default, so a hostile archive can't write
    outside the temporary folder."""
    if src.suffix.lower() == ".zip":
        return src
    if src.suffix.lower() not in CONVERTIBLE:
        raise ValueError(f"{src.suffix} archives aren't supported")
    import shutil
    import subprocess
    import tempfile
    work_dir.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix="unpack-", dir=work_dir))
    try:
        r = subprocess.run(["tar", "-x", "-f", str(src), "-C", str(tmp)],
                           capture_output=True, text=True, creationflags=0x08000000)  # no console window
        if r.returncode != 0:
            raise ValueError(f"couldn't unpack {src.name}: {(r.stderr or r.stdout).strip()[:300]}")
        out = work_dir / (src.stem + ".zip")
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
            for f in sorted(tmp.rglob("*")):
                if f.is_file():
                    z.write(f, f.relative_to(tmp).as_posix())
        return out
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def parse_modinfo(text: str) -> dict:
    info = {}
    for line in text.splitlines():
        k, sep, v = line.partition("=")
        if sep and k.strip():
            info[k.strip().lower()] = v.strip()
    return info


def pak_key(name: str) -> str:
    return "pak:" + name.lower()


def read_layout(path: Path) -> ArchiveLayout:
    lay = ArchiveLayout(path=path)
    if path.suffix.lower() != ".zip":
        lay.error = f"{path.suffix} archives need 7-Zip (not supported yet)"
        return lay
    try:
        zf = zipfile.ZipFile(path)
    except (zipfile.BadZipFile, OSError) as e:
        lay.error = f"can't open: {e}"
        return lay

    with zf:
        entries = [i for i in zf.infolist() if not i.is_dir()]
        names = [norm(i.filename) for i in entries]

        roots = sorted({str(PurePosixPath(n).parent) for n in names
                        if PurePosixPath(n).name.lower() == "modinfo.ini"}, key=len)
        roots = ["" if r == "." else r for r in roots]
        if not roots:
            roots = [_guess_root(names)]

        for root in roots:
            opt = InstallOption(root=root)
            prefix = (root + "/") if root else ""
            mi = prefix + "modinfo.ini"
            for i, n in zip(entries, names):
                if n.lower() == mi.lower():
                    opt.info = parse_modinfo(zf.read(i).decode("utf-8", errors="replace"))
            skip = {mi.lower()}
            if opt.info.get("screenshot"):
                skip.add((prefix + norm(opt.info["screenshot"])).lower())
            # A root nested inside this one belongs to another option.
            others = [r + "/" for r in roots if r != root and r.startswith(prefix)]
            for i, n in zip(entries, names):
                if not n.lower().startswith(prefix.lower()) or n.lower() in skip:
                    continue
                if any(n.lower().startswith(o.lower()) for o in others):
                    continue
                rel = n[len(prefix):]
                # Fluffy leaves top-level .txt files (readmes) out, but installs top-level .md.
                if "/" not in rel and rel.lower().endswith(".txt"):
                    continue
                if "/" not in rel and rel.lower().endswith(".pak"):
                    gp = pak_key(rel)
                else:
                    gp = rel
                opt.files[key(gp)] = ArchiveFile(gp, i.filename, i.CRC, i.file_size)
            lay.options.append(opt)
    return lay


def _guess_root(names):
    best = None
    for n in names:
        parts = n.split("/")
        for depth, part in enumerate(parts):
            is_root_dir = depth < len(parts) - 1 and part.lower() in GAME_ROOT_DIRS
            is_pak = depth == len(parts) - 1 and part.lower().endswith(".pak")
            if is_root_dir or is_pak:
                if best is None or depth < best[0]:
                    best = (depth, "/".join(parts[:depth]))
                break
    return best[1] if best else ""
