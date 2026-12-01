"""Install / enable / disable / remove / verify.

Every command first builds a Plan: the file steps it would take plus the new state. The
caller prints it, and only `apply()` touches the disk. Rules:

  * A file nobody manages that a mod is about to overwrite is copied to
    backups/originals/ first, and put back when the last mod using that path goes away.
  * Several mods may write the same file. The owners form a stack ordered by mod priority;
    the highest one's copy is on disk. Disabling it puts the next one's copy back.
  * If the copy on disk differs from what its owner installed (you edited a config, or
    deploy.ps1 refreshed a dev mod), it is copied to backups/edited/<time>/ before being
    replaced or deleted, and the plan says so.
"""
import copy
import datetime as dt
import os
import re
import shutil
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

from . import archive, known, nexus_names, state
from .paths import key, norm

PROTECTED_DIRS = {"reframework", "reframework/autorun", "reframework/plugins", "reframework/data",
                  "natives", "pak_mods"}
PAK_NUM_RX = re.compile(r"^x(\d{4})-", re.I)


def crc_of(p: Path) -> int:
    import zlib
    c = 0
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            c = zlib.crc32(chunk, c)
    return c & 0xFFFFFFFF


def now_stamp():
    return dt.datetime.now().strftime("%Y-%m-%d_%H%M%S")


@dataclass
class Step:
    op: str          # write | backup_original | restore_original | save_edited | delete
    path: str        # game-relative
    mod: str = ""    # mod whose copy is written
    note: str = ""


@dataclass
class Plan:
    title: str
    new_state: dict
    steps: list = field(default_factory=list)
    notes: list = field(default_factory=list)       # conflicts and other things worth reading
    archive_copy: tuple = None                       # (src, dst) to copy into the library first
    archive_delete: Path = None                      # library archive to delete afterwards
    # What earlier steps of this plan will have done to a path: key -> crc, or None if deleted.
    # Later planning reads this instead of the disk (e.g. replace = disable old + enable new).
    virtual: dict = field(default_factory=dict)
    remember_edited: bool = False       # Uninstall all: note where your edited files were saved
    restore_after: list = field(default_factory=list)   # Reinstall all: [(game path, saved copy)] to put back

    def summary(self):
        from collections import Counter
        c = Counter(s.op for s in self.steps)
        return ", ".join(f"{v} {k.replace('_', ' ')}" for k, v in c.items()) or "no file changes"


class Manager:
    def __init__(self, cfg):
        self.cfg = cfg
        self.game = cfg["game_dir"]
        self.st = state.load(cfg["state_file"])
        if self.st and known.link_known(self.st):        # e.g. your GitHub mods, taken over from Fluffy
            state.save(self.st, cfg["state_file"])

    def require_state(self):
        if self.st is None:
            raise SystemExit("No state yet. Run `mm adopt` first.")
        return self.st

    # ---------- planning helpers ----------

    def _crc_on_disk(self, path, plan=None):
        if plan is not None and key(path) in plan.virtual:
            return plan.virtual[key(path)]
        p = self.game / path
        return crc_of(p) if p.exists() else None

    def _mod_crc(self, st, mod_id, k):
        for mf in st["mods"][mod_id]["files"].values():
            if key(mf["path"]) == k:
                return mf["crc"]
        return None

    def _assign_pak_paths(self, plan, mod_id):
        """Give the mod's loose paks a pak_mods/x####-Name.pak path. The number is kept across
        disable/enable unless something else took it meanwhile. Higher numbers load later."""
        st = plan.new_state
        used = set()
        pm = self.game / "pak_mods"
        if pm.exists():                                  # includes paks nobody manages
            for f in pm.iterdir():
                m = PAK_NUM_RX.match(f.name)
                gone = plan.virtual.get(key(f"pak_mods/{f.name}"), 0) is None   # deleted earlier in this plan
                if m and not gone:
                    used.add(int(m.group(1)))
        for mid, mod in st["mods"].items():
            if mid != mod_id and mod["enabled"]:
                used |= {int(m.group(1)) for mf in mod["files"].values()
                         if (m := PAK_NUM_RX.match(Path(mf["path"]).name))}
        for ak, mf in st["mods"][mod_id]["files"].items():
            if not ak.startswith("pak:"):
                continue
            m = PAK_NUM_RX.match(Path(mf["path"]).name)
            if m and int(m.group(1)) not in used:
                used.add(int(m.group(1)))
                continue
            n = max(used, default=0) + 1
            mf["path"] = f"pak_mods/x{n:04d}-{Path(mf['entry']).stem.replace(' ', '')}.pak"
            used.add(n)

    def _plan_enable(self, plan, mod_id):
        st = plan.new_state
        mod = st["mods"][mod_id]
        if mod["enabled"]:
            plan.notes.append(f"{mod['name']} is already enabled.")
            return
        self._assign_pak_paths(plan, mod_id)
        mod["enabled"] = True
        rank = {m: i for i, m in enumerate(st["order"])}
        for mf in mod["files"].values():
            k = key(mf["path"])
            fe = st["files"].get(k)
            if fe is None:
                fe = {"path": mf["path"], "stack": [], "original": None}
                st["files"][k] = fe
                if self._crc_on_disk(mf["path"], plan) is not None:
                    fe["original"] = "originals/" + mf["path"]
                    plan.steps.append(Step("backup_original", mf["path"], note="not managed; backed up first"))
            top = fe["stack"][-1] if fe["stack"] else None
            fe["stack"].append(mod_id)
            fe["stack"].sort(key=lambda m: rank.get(m, 1 << 30))
            if fe["stack"][-1] == mod_id:
                if top:
                    disk = self._crc_on_disk(mf["path"], plan)
                    if disk is not None and disk != self._mod_crc(st, top, k):
                        plan.steps.append(Step("save_edited", mf["path"], note=f"edited copy of {st['mods'][top]['name']}"))
                    plan.notes.append(f"{mf['path']}: overrides {st['mods'][top]['name']}")
                plan.steps.append(Step("write", mf["path"], mod_id))
                plan.virtual[k] = mf["crc"]
            else:
                winner = st["mods"][fe["stack"][-1]]["name"]
                plan.notes.append(f"{mf['path']}: {winner} has higher priority, its copy stays")

    def _plan_disable(self, plan, mod_id):
        st = plan.new_state
        mod = st["mods"][mod_id]
        if not mod["enabled"]:
            plan.notes.append(f"{mod['name']} is already disabled.")
            return
        mod["enabled"] = False
        for mf in mod["files"].values():
            k = key(mf["path"])
            fe = st["files"].get(k)
            if not fe or mod_id not in fe["stack"]:
                continue
            was_top = fe["stack"][-1] == mod_id
            fe["stack"].remove(mod_id)
            if not was_top:
                continue
            disk = self._crc_on_disk(mf["path"], plan)
            if disk is not None and disk != mf["crc"]:
                plan.steps.append(Step("save_edited", mf["path"], note=f"edited copy of {mod['name']}"))
            if fe["stack"]:
                nxt = fe["stack"][-1]
                plan.steps.append(Step("write", mf["path"], nxt, note=f"back to {st['mods'][nxt]['name']}'s copy"))
                plan.virtual[k] = self._mod_crc(st, nxt, k)
            elif fe["original"]:
                plan.steps.append(Step("restore_original", mf["path"]))
                plan.virtual[k] = crc_of(self.cfg["backup_dir"] / fe["original"])
                del st["files"][k]
            else:
                if disk is not None:
                    plan.steps.append(Step("delete", mf["path"]))
                plan.virtual[k] = None
                del st["files"][k]

    # ---------- commands (return a Plan) ----------

    def plan_enable(self, ref):
        st = copy.deepcopy(self.require_state())
        mid = state.find_mod(st, ref)
        plan = Plan(f"Enable {st['mods'][mid]['name']}", st)
        self._plan_enable(plan, mid)
        return plan

    def plan_disable(self, ref):
        st = copy.deepcopy(self.require_state())
        mid = state.find_mod(st, ref)
        plan = Plan(f"Disable {st['mods'][mid]['name']}", st)
        self._plan_disable(plan, mid)
        return plan

    def plan_remove(self, ref):
        st = copy.deepcopy(self.require_state())
        mid = state.find_mod(st, ref)
        mod = st["mods"][mid]
        plan = Plan(f"Remove {mod['name']}", st)
        if mod["enabled"]:
            self._plan_disable(plan, mid)
        st["order"].remove(mid)
        del st["mods"][mid]
        if not any(m["archive"] == mod["archive"] for m in st["mods"].values()):
            plan.archive_delete = self.cfg["library_dir"] / mod["archive"]
        return plan

    def prepare(self, src: Path) -> Path:
        """A .zip version of src (converts .7z/.rar into data/tmp)."""
        try:
            return archive.prepare(src, self.cfg["data_dir"] / "tmp")
        except ValueError as e:
            raise SystemExit(str(e))

    def plan_install(self, src: Path, option=None, replace=None, name=None, meta=None):
        """meta: fields to set on the new mod record (e.g. version/source_date for a GitHub build)."""
        st = copy.deepcopy(self.require_state())
        src = self.prepare(src)
        lay = archive.read_layout(src)
        if lay.error:
            raise SystemExit(f"{src.name}: {lay.error}")
        if not lay.options:
            raise SystemExit(f"{src.name}: nothing to install")
        if len(lay.options) > 1 and option is None:
            roots = "\n".join(f"  --option \"{o.root}\"  ({o.info.get('name', o.root)})" for o in lay.options)
            raise SystemExit(f"{src.name} has several install options; pick one:\n{roots}")
        opt = lay.single or next((o for o in lay.options if o.root.lower() == option.lower()), None)
        if opt is None:
            raise SystemExit(f"No option '{option}' in {src.name}")
        if not opt.files:
            raise SystemExit(f"{src.name}: the chosen option has no files")

        lib = self.cfg["library_dir"]
        dst = lib / src.name
        if src.resolve().parent != lib.resolve():
            n = 2
            while dst.exists() and not _same_file(src, dst):
                dst = lib / f"{src.stem} ({n}){src.suffix}"
                n += 1
        nn = nexus_names.parse(src.stem)
        mod_name = name or opt.info.get("name") or (nn.name if nn else src.stem)

        old_id = state.find_mod(st, replace) if replace else None
        mid = old_id or state.slug(mod_name, set(st["mods"]))     # an update keeps the mod's id
        if old_id:
            old_m = st["mods"][old_id]
            new_ver = (meta or {}).get("version") or opt.info.get("version") or (nn.version if nn else "") or "?"
            plan = Plan(f"Update {state.display_name(old_m)}: {old_m['version'] or '?'} → {new_ver}", st)
        else:
            plan = Plan(f"Install {mod_name}", st)
        if dst.resolve() != src.resolve() and not dst.exists():
            plan.archive_copy = (src, dst)

        mod = {
            "name": mod_name, "kind": "nexus" if nn else "local",
            "nexus_id": nn.mod_id if nn else 0,
            "version": opt.info.get("version") or (nn.version if nn else ""),
            "archive": dst.name, "option_root": opt.root, "enabled": False,
            "added": dt.datetime.now().isoformat(timespec="seconds"),
            "files": {ak: {"path": af.game_path, "entry": af.entry, "crc": af.crc}
                      for ak, af in opt.files.items()},
        }
        dd = self.cfg["dev_dir"]
        dev = [d.name for d in dd.iterdir() if d.is_dir() and (d / "modinfo.ini").exists()] if dd and dd.is_dir() else []
        if any(src.stem.lower() == d.lower() or src.stem.lower().startswith(d.lower() + "-") for d in dev):
            mod["kind"], mod["own"] = "local", True        # a release of one of your own mods
        if not mod["nexus_id"]:
            gh = known.find(mod_name, src.stem, opt.info)  # released on GitHub: updates come from there
            if gh:
                mod["source"], mod["kind"] = gh, "github"

        if old_id:
            # Take the old version out first (same id, same place in the order), then put
            # the new one in. Loose paks keep their numbers where the names match.
            old = st["mods"][old_id]
            was_enabled = old["enabled"]
            if was_enabled:
                self._plan_disable(plan, old_id)
            for ak, mf in mod["files"].items():
                if ak in old["files"] and ak.startswith("pak:"):
                    mf["path"] = old["files"][ak]["path"]
            if mod["kind"] in ("local", "github") and old["kind"] == "nexus":
                mod["kind"], mod["nexus_id"] = old["kind"], old["nexus_id"]   # you linked it to Nexus
                mod.pop("source", None)
            if old.get("source"):                      # e.g. RE Framework keeps its GitHub source
                mod["source"], mod["kind"], mod["nexus_id"] = old["source"], old["kind"], old["nexus_id"]
                mod["name"] = state.strip_version(old["name"])     # no stale "2.0.2" after updating
            mod["added"] = old["added"]
            mod.update(meta or {})
            st["mods"][mid] = mod
            others = [m for k, m in st["mods"].items() if k != mid]
            if old["archive"] != dst.name and not any(m["archive"] == old["archive"] for m in others):
                plan.archive_delete = lib / old["archive"]
            if was_enabled:
                self._plan_enable(plan, mid)
        else:
            mod.update(meta or {})
            st["mods"][mid] = mod
            st["order"].append(mid)
            self._plan_enable(plan, mid)
        return plan

    def plan_uninstall_all(self):
        """Take every installed mod out of the game (vanilla). They stay in the library, and the
        set that was on is remembered so plan_reinstall_all can put exactly those back."""
        st = copy.deepcopy(self.require_state())
        on = [m for m in st["order"] if st["mods"][m]["enabled"]]
        plan = Plan(f"Uninstall all mods ({len(on)})", st)
        for mid in reversed(on):                 # highest priority first: nothing gets rewritten
            self._plan_disable(plan, mid)
        st["uninstalled_all"] = on
        plan.remember_edited = True
        if any(s.op == "save_edited" for s in plan.steps):
            plan.notes.append("Files you edited are saved first and put back by Reinstall all.")
        return plan

    def plan_reinstall_all(self):
        """Put back the mods that Uninstall all took out, in their original order."""
        st = copy.deepcopy(self.require_state())
        ids = [m for m in st.get("uninstalled_all", []) if m in st["mods"] and not st["mods"][m]["enabled"]]
        plan = Plan(f"Reinstall all mods ({len(ids)})", st)
        rank = {m: i for i, m in enumerate(st["order"])}
        for mid in sorted(ids, key=rank.get):    # lowest first, so the right copy ends on top
            self._plan_enable(plan, mid)
        st.pop("uninstalled_all", None)
        # Your edited files (e.g. a mod's config) come back as you had them, not as defaults.
        for path, saved in st.pop("uninstalled_edited", []):
            if key(path) in st["files"] and Path(saved).exists():
                plan.restore_after.append((path, Path(saved)))
                plan.notes.append(f"{path}: your edited copy is put back")
        return plan

    def plan_move(self, ref, new_index):
        """Change a mod's priority (0 = lowest). Shared files get the new winner's copy."""
        st = copy.deepcopy(self.require_state())
        mid = state.find_mod(st, ref)
        order = st["order"]
        new_index = max(0, min(new_index, len(order) - 1))
        plan = Plan(f"Move {st['mods'][mid]['name']} to position {new_index + 1}", st)
        order.remove(mid)
        order.insert(new_index, mid)
        rank = {m: i for i, m in enumerate(order)}
        for k, fe in st["files"].items():
            if mid not in fe["stack"] or len(fe["stack"]) < 2:
                continue
            old_top = fe["stack"][-1]
            fe["stack"].sort(key=lambda m: rank[m])
            new_top = fe["stack"][-1]
            if new_top == old_top:
                continue
            disk = self._crc_on_disk(fe["path"], plan)
            if disk is not None and disk != self._mod_crc(st, old_top, k):
                plan.steps.append(Step("save_edited", fe["path"], note=f"edited copy of {st['mods'][old_top]['name']}"))
            plan.steps.append(Step("write", fe["path"], new_top, note=f"{st['mods'][new_top]['name']} now wins"))
            plan.virtual[k] = self._mod_crc(st, new_top, k)
        # Paks: load order follows the number, so renumber this mod's paks to match.
        if any(ak.startswith("pak:") for ak in st["mods"][mid]["files"]) and st["mods"][mid]["enabled"]:
            plan.notes.append("Pak load order follows pak numbers, which this move doesn't change.")
        return plan

    def set_nexus(self, ref, nexus_id: int, version=None, source_date=None):
        """Link a mod to a Nexus page (or unlink with 0). It then sits under Nexus Mods and gets
        update checks. source_date (YYYY-MM-DD) says when the installed copy was made, for mods
        whose installed version Nexus doesn't list."""
        st = self.require_state()
        mid = state.find_mod(st, ref)
        m = st["mods"][mid]
        m["nexus_id"] = int(nexus_id)
        m["kind"] = "nexus" if nexus_id else "local"
        m.pop("source", None)                  # a Nexus link (or none) replaces a GitHub one
        if version is not None:
            m["version"] = version
        if source_date is not None:
            if source_date:
                m["source_date"] = source_date
            else:
                m.pop("source_date", None)
        state.save(st, self.cfg["state_file"])
        _log_line(self.cfg["data_dir"], f"Linked {m['name']} to Nexus mod {nexus_id}")
        return mid

    def set_github(self, ref, repo, asset="*.zip", version=None, source_date=None):
        """Update a mod from a GitHub repository's releases. RE Framework becomes the core mod;
        anything else sits under GitHub Mods. asset: which release file (* matches anything)."""
        st = self.require_state()
        mid = state.find_mod(st, ref)
        m = st["mods"][mid]
        kind = "core" if asset.lower() == "reframework.zip" else "github"
        m.update(kind=kind, nexus_id=0, source={"type": "github", "repo": repo, "asset": asset})
        if version is not None:
            m["version"] = version
        if source_date:
            m["source_date"] = source_date
        state.save(st, self.cfg["state_file"])
        _log_line(self.cfg["data_dir"], f"{m['name']} now updates from GitHub {repo} ({asset})")
        return mid

    def rename(self, ref, new_name):
        st = self.require_state()
        mid = state.find_mod(st, ref)
        st["mods"][mid]["name"] = new_name.strip() or st["mods"][mid]["name"]
        state.save(st, self.cfg["state_file"])

    def conflicts(self, mod_id):
        """Files this mod shares with others: [(path, winner_id, [other ids])]."""
        st = self.require_state()
        out = []
        for fe in st["files"].values():
            if mod_id in fe["stack"] and len(fe["stack"]) > 1:
                out.append((fe["path"], fe["stack"][-1], [m for m in fe["stack"] if m != mod_id]))
        return sorted(out)

    def verify(self):
        st = self.require_state()
        problems = []
        for k, fe in st["files"].items():
            if not fe["stack"]:
                problems.append(("orphan", fe["path"], "no owner"))
                continue
            top = fe["stack"][-1]
            disk = self._crc_on_disk(fe["path"])
            want = self._mod_crc(st, top, k)
            if disk is None:
                problems.append(("missing", fe["path"], st["mods"][top]["name"]))
            elif disk != want:
                problems.append(("edited", fe["path"], st["mods"][top]["name"]))
        return problems

    # ---------- applying ----------

    def apply(self, plan: Plan, log=print, progress=None):
        """progress(done, total) is called after each file step."""
        stamp = now_stamp()
        total = max(1, len(plan.steps))
        bdir = self.cfg["backup_dir"]
        lib = self.cfg["library_dir"]
        if plan.archive_copy:
            lib.mkdir(parents=True, exist_ok=True)
            src, dst = plan.archive_copy
            tmp_dir = self.cfg["data_dir"] / "tmp"
            if tmp_dir.resolve() in src.resolve().parents:
                shutil.move(str(src), str(dst))      # a converted .7z/.rar: move, don't copy
            else:
                shutil.copy2(src, dst)
        zips = {}

        def mod_zip(mod_id):
            arc = plan.new_state["mods"].get(mod_id) or self.st["mods"][mod_id]
            p = lib / arc["archive"]
            if p not in zips:
                zips[p] = zipfile.ZipFile(p)
            return zips[p], arc

        try:
            for i, s in enumerate(plan.steps, 1):
                if progress:
                    progress(i - 1, total)
                target = self.game / s.path
                if s.op == "backup_original":
                    _copy(target, bdir / "originals" / s.path)
                elif s.op == "save_edited":
                    _copy(target, bdir / "edited" / stamp / s.path)
                elif s.op == "restore_original":
                    _copy(bdir / "originals" / s.path, target)
                    (bdir / "originals" / s.path).unlink()
                elif s.op == "delete":
                    if target.exists():
                        target.unlink()
                    _prune(target.parent, self.game)
                elif s.op == "write":
                    zf, mod = mod_zip(s.mod)
                    mf = next(m for m in mod["files"].values() if key(m["path"]) == key(s.path))
                    _extract(zf, mf["entry"], target)
                log(f"  {s.op:16} {s.path}" + (f"  ({s.note})" if s.note else ""))
            if progress:
                progress(total, total)
            for path, saved in plan.restore_after:
                _copy(saved, self.game / path)
                log(f"  {'restore edited':16} {path}")
            if plan.remember_edited:
                plan.new_state["uninstalled_edited"] = [
                    [s.path, str(bdir / "edited" / stamp / s.path)] for s in plan.steps if s.op == "save_edited"]
        finally:
            for z in zips.values():
                z.close()
            # Save whatever was done; a half-applied plan is still described by new_state
            # closely enough for verify to point at any leftovers.
            state.save(plan.new_state, self.cfg["state_file"])
            self.st = plan.new_state
            _log_line(self.cfg["data_dir"], f"{plan.title}: {plan.summary()}")
        if plan.archive_delete and plan.archive_delete.exists():
            plan.archive_delete.unlink()
        edited = [s for s in plan.steps if s.op == "save_edited"]
        if edited:
            log(f"Edited files were saved to {bdir / 'edited' / stamp}")
        # [(game path, saved copy, still managed now?)] so the caller can offer to put them back.
        return [(s.path, bdir / "edited" / stamp / s.path, key(s.path) in plan.new_state["files"])
                for s in edited]

    def restore_edited(self, path, saved: Path):
        """Put a saved edited copy back over the managed file (it then shows as 'edited')."""
        _copy(saved, self.game / path)
        _log_line(self.cfg["data_dir"], f"Restored your edited {path}")


def game_running(exe="DD2.exe") -> bool:
    """Is the game running? Its files (dinput8.dll above all) are locked while it is."""
    import subprocess
    try:
        r = subprocess.run(["tasklist", "/FI", f"IMAGENAME eq {exe}", "/FO", "CSV", "/NH"],
                           capture_output=True, text=True, creationflags=0x08000000, timeout=10)
        return exe.lower() in r.stdout.lower()
    except (OSError, subprocess.SubprocessError):
        return False


def _same_file(a: Path, b: Path):
    return a.stat().st_size == b.stat().st_size and crc_of(a) == crc_of(b)


def _copy(src: Path, dst: Path):
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_name(dst.name + ".mmtmp")
    shutil.copy2(src, tmp)
    os.replace(tmp, dst)


def _extract(zf, entry, dst: Path):
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_name(dst.name + ".mmtmp")
    with zf.open(entry) as r, open(tmp, "wb") as w:
        shutil.copyfileobj(r, w, 1 << 20)
    os.replace(tmp, dst)


def _prune(d: Path, game: Path):
    while d != game and game in d.parents:
        rel = norm(str(d.relative_to(game))).lower()
        if rel in PROTECTED_DIRS:
            break
        try:
            d.rmdir()          # only succeeds when empty
        except OSError:
            break
        d = d.parent


def _log_line(data_dir: Path, text):
    data_dir.mkdir(parents=True, exist_ok=True)
    with open(data_dir / "log.txt", "a", encoding="utf-8") as f:
        f.write(f"{dt.datetime.now().isoformat(timespec='seconds')}  {text}\n")
