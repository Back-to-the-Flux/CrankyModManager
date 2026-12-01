"""Stage 1: work out how to take over what Fluffy installed. Read-only: nothing here writes
to the game folder or to Fluffy's files."""
import re
import zlib
from dataclasses import dataclass, field
from pathlib import Path

from . import archive, fluffy, known, nexus_names
from .paths import key, norm

PAK_RX = re.compile(r"^pak_mods/x\d+-(.+\.pak)$", re.I)
SCAN_DIRS = ["reframework/autorun", "reframework/plugins", "natives", "pak_mods"]


def crc_of(p: Path) -> int:
    c = 0
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            c = zlib.crc32(chunk, c)
    return c & 0xFFFFFFFF


def match_key(game_path: str) -> str:
    """Key used to compare an installed path with an archive entry (paks lose their number)."""
    m = PAK_RX.match(norm(game_path))
    return archive.pak_key(m.group(1)) if m else key(game_path)


@dataclass
class FileCheck:
    path: str
    status: str            # ok | missing | overwritten | changed | unverified
    note: str = ""


@dataclass
class AdoptedMod:
    section: str
    name: str
    kind: str                         # nexus | dev | local
    nexus_id: int = 0
    version: str = ""
    archive: Path = None
    option_root: str = ""
    match: str = ""                   # exact | partial | none
    match_score: float = 0.0
    files: list = field(default_factory=list)       # FileCheck
    extra_in_archive: list = field(default_factory=list)  # archive files Fluffy didn't record
    problems: list = field(default_factory=list)


@dataclass
class DevMod:
    name: str
    folder: Path
    files: dict      # key -> (game_path, source Path)


@dataclass
class Report:
    header: dict
    mods: list
    shared: dict                     # key -> [sections]
    untracked: list                  # (path, note)
    unused_archives: list            # (archive Path, option root, reason)
    unreadable_archives: list        # (archive Path, error)
    dev_mods: list


def find_dev_mods(dev_dir: Path):
    out = []
    if not dev_dir or not dev_dir.is_dir():
        return out
    for d in sorted(p for p in dev_dir.iterdir() if p.is_dir()):
        if not (d / "modinfo.ini").exists():
            continue
        files = {}
        for f in d.rglob("*"):
            if f.is_file() and f.name.lower() != "modinfo.ini":
                gp = norm(str(f.relative_to(d)))
                files[key(gp)] = (gp, f)
        out.append(DevMod(d.name, d, files))
    return out


def build(cfg) -> Report:
    game = cfg["game_dir"]
    header, fmods = fluffy.read_installed(cfg["fluffy_installed_ini"])
    dev_mods = find_dev_mods(cfg["dev_dir"])
    dev_names = {d.name.lower(): d for d in dev_mods}

    # Every install option of every archive in Fluffy's Mods folder.
    layouts, unreadable = [], []
    for p in sorted(cfg["fluffy_mods_dir"].iterdir()):
        if p.is_file() and p.suffix.lower() in (".zip", ".7z", ".rar"):
            lay = archive.read_layout(p)
            if lay.error:
                unreadable.append((p, lay.error))
            else:
                layouts.append(lay)
    options = [(lay, opt) for lay in layouts for opt in lay.options]

    # Each archive option can back only one installed mod: hand them out best match first,
    # so a stale section whose archive is gone doesn't borrow its successor's archive.
    pairs = []
    for i, fm in enumerate(fmods):
        sec_keys = {match_key(f) for f in fm.files}
        for j, (lay, opt) in enumerate(options):
            inter = len(sec_keys & set(opt.files))
            if inter:
                score = inter / len(sec_keys | set(opt.files))      # Jaccard: rewards exact matches
                pairs.append((score, _name_affinity(fm, lay, opt), i, j))
    assigned, taken = {}, {}
    for score, _, i, j in sorted(pairs, reverse=True):
        if i not in assigned and j not in taken:
            assigned[i], taken[j] = (options[j], score), i

    used = set()
    mods = []
    for i, fm in enumerate(fmods):
        rival = None
        if i not in assigned:
            claims = [(s, j) for s, _, ii, j in pairs if ii == i]
            if claims:
                rival = fmods[taken[max(claims)[1]]].section if max(claims)[1] in taken else None
        mods.append(_adopt_one(fm, assigned.get(i), rival, used, game, dev_names))

    # Files claimed by more than one section.
    owners = {}
    for m in mods:
        for fc in m.files:
            owners.setdefault(key(fc.path), []).append(m.section)
    shared = {k: v for k, v in owners.items() if len(v) > 1}

    # Explain 'changed' files that a later mod overwrote with its own copy.
    _explain_overwrites(mods, options, game)

    # Files on disk in mod folders that no section recorded.
    untracked = []
    dev_index = {k: (d, gp, src) for d in dev_mods for k, (gp, src) in d.files.items()}
    for sd in SCAN_DIRS:
        base = game / sd
        if not base.exists():
            continue
        for f in base.rglob("*"):
            if not f.is_file():
                continue
            gp = norm(str(f.relative_to(game)))
            if key(gp) in owners:
                continue
            if key(gp) in dev_index:
                d, _, src = dev_index[key(gp)]
                same = crc_of(f) == crc_of(src)
                untracked.append((gp, f"dev mod {d.name} ({'same as source' if same else 'differs from source'})"))
            else:
                untracked.append((gp, ""))

    unused = []
    for lay, opt in options:
        if (lay.path, opt.root) not in used:
            unused.append((lay.path, opt.root, "not installed"))

    return Report(header, mods, shared, untracked, unused, unreadable, dev_mods)


def _adopt_one(fm, assignment, rival, used, game: Path, dev_names) -> AdoptedMod:
    sec_keys = {match_key(f) for f in fm.files}
    best, best_score = (assignment if assignment else (None, 0.0))

    nn = nexus_names.parse(fm.section)
    name = fm.name or fm.section
    if nn and name == fm.section:          # Fluffy fell back to the raw download name
        name = nn.name
    m = AdoptedMod(section=fm.section, name=name, kind="local")
    if best:
        lay, opt = best
        used.add((lay.path, opt.root))
        m.archive, m.option_root, m.match_score = lay.path, opt.root, best_score
        m.match = "exact" if best_score == 1.0 else "partial"
        nn = nexus_names.parse(lay.path.stem) or nn
        if opt.info.get("name"):
            m.name = opt.info["name"]
        if opt.info.get("version"):
            m.version = opt.info["version"]
        m.extra_in_archive = sorted(af.game_path for k, af in opt.files.items() if k not in sec_keys)
    else:
        m.match = "none"
        if rival:
            m.problems.append(f"its archive is gone; the closest archive belongs to `{rival}` "
                              "(probably an older copy of the same mod that was never removed)")
        else:
            m.problems.append("no archive in Fluffy's Mods folder matches the installed files")

    if nn:
        m.kind, m.nexus_id = "nexus", nn.mod_id
        m.version = m.version or nn.version
    stem = (m.archive.stem if m.archive else fm.section).lower()
    for dn in dev_names:
        if stem == dn or stem.startswith(dn + "-") or fm.section.lower() == dn:
            m.kind = "dev"

    arch_files = best[1].files if best else {}
    for f in fm.files:
        p = game / f
        af = arch_files.get(match_key(f))
        if not p.exists():
            m.files.append(FileCheck(f, "missing"))
        elif af is None:
            m.files.append(FileCheck(f, "unverified", "not in matched archive"))
        elif crc_of(p) == af.crc:
            m.files.append(FileCheck(f, "ok"))
        else:
            m.files.append(FileCheck(f, "changed"))
    n_missing = sum(fc.status == "missing" for fc in m.files)
    if n_missing:
        m.problems.append(f"{n_missing} installed file(s) are missing from the game folder")
    return m


def to_state(rep, cfg):
    """Turn the report into a manager state. Returns (state, [(archive src, library dst)], skipped).
    Fluffy's install order is kept as the priority order (later sections were installed later)."""
    from . import state as st_mod
    st = st_mod.empty()
    copies, skipped = [], []
    lib = cfg["library_dir"]
    for m in rep.mods:
        if not m.archive:
            skipped.append((m.name, "no archive"))
            continue
        lay = archive.read_layout(m.archive)
        opt = next(o for o in lay.options if o.root == m.option_root)
        mid = st_mod.slug(m.name, st["mods"])
        files = {}
        for fc in m.files:
            ak = match_key(fc.path)
            af = opt.files.get(ak)
            if af is None:
                skipped.append((m.name, f"{fc.path} not in archive"))
                continue
            files[ak] = {"path": fc.path, "entry": af.entry, "crc": af.crc}
        st["mods"][mid] = {
            "name": m.name, "kind": "local" if m.kind == "dev" else m.kind, "own": m.kind == "dev",
            "nexus_id": m.nexus_id, "version": m.version,
            "archive": m.archive.name, "option_root": m.option_root, "enabled": True,
            "added": "adopted from Fluffy", "files": files,
        }
        if not m.nexus_id:
            gh = known.find(m.name, m.archive.stem, opt.info)   # released on GitHub (known.py)
            if gh:
                st["mods"][mid].update(kind="github", source=gh)
        st["order"].append(mid)
        copies.append((m.archive, lib / m.archive.name))
        for mf in files.values():
            fe = st["files"].setdefault(key(mf["path"]), {"path": mf["path"], "stack": [], "original": None})
            fe["stack"].append(mid)
    return st, copies, skipped


def _name_affinity(fm, lay, opt) -> int:
    names = {lay.path.stem.lower(), opt.root.split("/")[-1].lower(), opt.info.get("name", "").lower()}
    s = 0
    if fm.section.lower() in names:
        s += 2
    if fm.name and fm.name.lower() in names:
        s += 1
    return s


def _explain_overwrites(mods, options, game):
    by_key = {}
    for lay, opt in options:
        for k, af in opt.files.items():
            by_key.setdefault(k, []).append((lay, af))
    section_by_archive = {m.archive: m.section for m in mods if m.archive}
    for m in mods:
        for fc in m.files:
            if fc.status != "changed":
                continue
            disk = crc_of(game / fc.path)
            for lay, af in by_key.get(match_key(fc.path), []):
                if lay.path != m.archive and af.crc == disk:
                    who = section_by_archive.get(lay.path, lay.path.name + " (archive not installed)")
                    fc.status, fc.note = "overwritten", f"by {who}"
                    break
        n_changed = sum(fc.status == "changed" for fc in m.files)
        if n_changed:
            m.problems.append(f"{n_changed} file(s) differ from the archive and from every other mod")


# ---------- carrying it out (first-run setup and `manage.py adopt`) ----------

def safety_backup(cfg, progress=None):
    """Zip the mod folders as they are now, before the manager takes them over."""
    import zipfile
    from . import ops
    game = cfg["game_dir"]
    out = cfg["backup_dir"] / f"pre-adopt-{ops.now_stamp()}.zip"
    out.parent.mkdir(parents=True, exist_ok=True)
    files = [f for d in ("reframework", "natives", "pak_mods") if (game / d).exists()
             for f in (game / d).rglob("*") if f.is_file()]
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=1) as z:
        for i, f in enumerate(files):
            z.write(f, str(f.relative_to(game)))
            if progress:
                progress(i + 1, len(files))
        for f in (game / "dinput8.dll", cfg["fluffy_installed_ini"]):
            if f and f.exists():
                z.write(f, f"_extra/{f.name}" if f.parent != game else f.name)
    return out


def execute(cfg, rep=None, progress=None):
    """Adopt Fluffy's mods: safety backup, copy their archives to the library, write state.json.
    Returns (state, backup zip, skipped). progress(text) is called as it goes."""
    import shutil
    from . import ops, state as st_mod
    say = progress or (lambda text: None)
    if cfg["state_file"].exists():
        raise RuntimeError(f"Already set up: {cfg['state_file']} exists.")
    rep = rep or build(cfg)
    st, copies, skipped = to_state(rep, cfg)
    backup = safety_backup(cfg, lambda i, n: say(f"Safety backup: {i} of {n} files"))
    cfg["library_dir"].mkdir(parents=True, exist_ok=True)
    for i, (src, dst) in enumerate(copies, 1):
        say(f"Copying mod archives: {i} of {len(copies)}")
        if not dst.exists():
            shutil.copy2(src, dst)
    st_mod.save(st, cfg["state_file"])
    ops._log_line(cfg["data_dir"], f"Adopted {len(st['mods'])} mods from Fluffy; backup {backup.name}")
    return st, backup, skipped


def start_fresh(cfg):
    """No Fluffy: start with nothing installed. Files already in the game folder are left alone."""
    from . import ops, state as st_mod
    if cfg["state_file"].exists():
        raise RuntimeError(f"Already set up: {cfg['state_file']} exists.")
    st = st_mod.empty()
    st_mod.save(st, cfg["state_file"])
    ops._log_line(cfg["data_dir"], "Started fresh (no Fluffy mods adopted)")
    return st
