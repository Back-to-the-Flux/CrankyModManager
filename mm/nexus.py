"""Nexus Mods update checks (API v1), same logic as tools/nexus-check.ps1.

The API key is the one saved by `nexus-check.ps1 -SetKey`: a PowerShell SecureString in
%LOCALAPPDATA%\\NexusCheck\\apikey.dat, which is DPAPI-encrypted for this Windows user. We
decrypt it with the same Windows call PowerShell uses. NEXUS_API_KEY overrides it.

Results are cached in data/nexus_cache.json so the window can show them straight away.
"""
import ctypes
import ctypes.wintypes as wt
import datetime as dt
import json
import os
import re
import urllib.error
import urllib.request
from pathlib import Path

from . import nexus_names, state

API = "https://api.nexusmods.com/v1/games/{game}/mods/{id}{suffix}.json"
HEADERS = {"Application-Name": "CrankyModManager", "Application-Version": "1.0.0"}
KEY_FILE = Path(os.environ.get("LOCALAPPDATA", "")) / "NexusCheck" / "apikey.dat"


class NexusError(Exception):
    pass


# ---------- API key ----------

class _Blob(ctypes.Structure):
    _fields_ = [("cbData", wt.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]


def _dpapi_decrypt(data: bytes) -> bytes:
    inp = _Blob(len(data), ctypes.cast(ctypes.create_string_buffer(data, len(data)), ctypes.POINTER(ctypes.c_char)))
    out = _Blob()
    if not ctypes.windll.crypt32.CryptUnprotectData(ctypes.byref(inp), None, None, None, None, 0, ctypes.byref(out)):
        raise NexusError("Couldn't decrypt the saved API key (was it saved by another Windows user?)")
    try:
        return ctypes.string_at(out.pbData, out.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(out.pbData)


def api_key() -> str:
    if os.environ.get("NEXUS_API_KEY"):
        k = os.environ["NEXUS_API_KEY"]
    elif KEY_FILE.exists():
        # ConvertFrom-SecureString without -Key writes the DPAPI blob as hex; the secret is UTF-16LE.
        blob = bytes.fromhex(KEY_FILE.read_text(encoding="ascii").strip())
        k = _dpapi_decrypt(blob).decode("utf-16-le")
    else:
        raise NexusError("No Nexus API key saved. Add it in Settings (copy your key on "
                         "nexusmods.com > Site preferences > API Keys first).")
    return re.sub(r"[\s\x00-\x1f\x7f]", "", k)


def clean_key(k: str) -> str:
    return re.sub(r"[\s\x00-\x1f\x7f]", "", k or "")


def _dpapi_encrypt(data: bytes) -> bytes:
    buf = ctypes.create_string_buffer(data, len(data))
    inp = _Blob(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
    out = _Blob()
    if not ctypes.windll.crypt32.CryptProtectData(ctypes.byref(inp), None, None, None, None, 0, ctypes.byref(out)):
        raise NexusError("Windows couldn't encrypt the key")
    try:
        return ctypes.string_at(out.pbData, out.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(out.pbData)


def save_key(key: str):
    """Store the key encrypted for this Windows user, in the same file and format
    `nexus-check.ps1 -SetKey` uses (so both keep working)."""
    blob = _dpapi_encrypt(clean_key(key).encode("utf-16-le"))
    KEY_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = KEY_FILE.with_suffix(".tmp")
    tmp.write_text(blob.hex(), encoding="ascii")
    os.replace(tmp, KEY_FILE)


def remove_key():
    KEY_FILE.unlink(missing_ok=True)


def has_key() -> bool:
    return bool(os.environ.get("NEXUS_API_KEY")) or KEY_FILE.exists()


def validate(key: str = None) -> dict:
    """Ask Nexus who the key belongs to. Returns {'name', 'is_premium', ...}; raises on a bad key."""
    k = clean_key(key) if key is not None else api_key()
    req = urllib.request.Request("https://api.nexusmods.com/v1/users/validate.json",
                                 headers=dict(HEADERS, apikey=k))
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        if e.code == 401:
            raise NexusError("Nexus doesn't accept this key.") from e
        raise NexusError(f"Nexus answered HTTP {e.code}") from e
    except urllib.error.URLError as e:
        raise NexusError(f"Can't reach Nexus: {e.reason}") from e


# ---------- API ----------

class Client:
    def __init__(self, game="dragonsdogma2", key=None):
        self.game = game
        self.headers = dict(HEADERS, apikey=key or api_key())
        self.remaining = None

    def get(self, mod_id, suffix=""):
        url = API.format(game=self.game, id=mod_id, suffix=suffix)
        req = urllib.request.Request(url, headers=self.headers)
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                self.remaining = r.headers.get("X-RL-Daily-Remaining", self.remaining)
                return json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            if e.code == 401:
                raise NexusError("Nexus rejected the API key (401). Save it again with nexus-check.ps1 -SetKey.")
            raise NexusError(f"HTTP {e.code} for mod {mod_id}") from e
        except urllib.error.URLError as e:
            raise NexusError(f"Can't reach Nexus: {e.reason}") from e


def _date(ts):
    return dt.datetime.fromtimestamp(ts).strftime("%Y-%m-%d") if ts else ""


def _successor(file, updates):
    """Follow old_file_id -> new_file_id forward in time (some authors link back to old files)."""
    cur, ts, seen = file["file_id"], file["uploaded_timestamp"], set()
    while True:
        nxt = [u for u in updates if u["old_file_id"] == cur and u["uploaded_timestamp"] > ts]
        if not nxt:
            return cur
        n = max(nxt, key=lambda u: u["uploaded_timestamp"])
        if n["new_file_id"] in seen:
            return cur
        seen.add(cur)
        cur, ts = n["new_file_id"], n["uploaded_timestamp"]


def file_name_hint(mod):
    """The Nexus file's own name, as best we know it (from the downloaded archive's name)."""
    nn = nexus_names.parse(Path(mod["archive"]).stem)
    return nn.name if nn else state.display_name(mod)


def _bare_name(f):
    """A Nexus file's name without its own version, for spotting real renames:
    'Mixed Area Music 1.6' and 'Mixed Area Music' are the same file."""
    name = (f.get("name") or "").lower()
    ver = (f.get("version") or "").lower()
    for v in {ver, ver.split("-")[0]} - {""}:
        name = name.replace(v, "")
    return "".join(ch for ch in name if ch.isalnum())


def evaluate(mod, info, files_resp):
    """Compare one installed mod with its Nexus data. Returns a result dict."""
    r = {"status": "ok", "latest": mod["version"], "uploaded": "", "file_id": None,
         "file_name": "", "note": "", "mod_version": info.get("version", "")}
    if info.get("status") != "published":
        why = {"wastebinned": "deleted by author", "hidden": "hidden by author",
               "under_moderation": "under moderation"}.get(info.get("status"), info.get("status"))
        r.update(status="gone", latest="", note=f"removed from Nexus ({why})")
        return r
    files = files_resp.get("files", [])
    updates = files_resp.get("file_updates", [])
    hint = file_name_hint(mod).lower()
    ver = mod["version"]
    by_ver = [f for f in files if f.get("version") == ver or f.get("version") == ver.lstrip("vV")]
    mine = next((f for f in by_ver if (f.get("name") or "").lower() == hint), None)
    if mine is None and by_ver:
        mine = max(by_ver, key=lambda f: f["uploaded_timestamp"])

    if mine:
        new_id = _successor(mine, updates)
        if new_id != mine["file_id"]:
            nf = next((f for f in files if f["file_id"] == new_id), None)
            r["status"] = "update"
            if nf:
                r.update(latest=nf.get("version", "?"), uploaded=_date(nf["uploaded_timestamp"]),
                         file_id=nf["file_id"], file_name=nf.get("name", ""))
                if _bare_name(nf) != _bare_name(mine):
                    r["note"] = f"now called: {nf.get('name')}"
            else:
                r.update(latest="?", note="newer file not listed")
        elif mine.get("category_name") in ("OLD_VERSION", "ARCHIVED"):
            # Moved out of the main files. Only a newer main file is an update: authors also
            # archive a version while they rework or pull it, with nothing to replace it yet.
            newer = [f for f in files if f.get("category_name") in ("MAIN", "UPDATE")
                     and (version_key(f.get("version", "")) > version_key(ver)
                          or f["uploaded_timestamp"] > mine["uploaded_timestamp"])]
            same = [f for f in newer if _bare_name(f) == _bare_name(mine)]
            nf = max(same or newer, key=lambda f: f["uploaded_timestamp"]) if newer else None
            where = "archived" if mine.get("category_name") == "ARCHIVED" else "moved to old versions"
            if nf:
                r.update(status="update", latest=nf.get("version", "?"), uploaded=_date(nf["uploaded_timestamp"]),
                         file_id=nf["file_id"], file_name=nf.get("name", ""),
                         note=f"your file was {where}")
            else:
                r.update(note=f"the author {where} your file; nothing newer on Nexus yet")
        else:
            r["file_id"] = mine["file_id"]
    else:
        # The installed version isn't listed (a GitHub build, or a copy from a mod page that
        # was re-uploaded under a new id). Compare dates instead: only a main file uploaded
        # after our copy was made counts as an update.
        main = [f for f in files if f.get("category_name") == "MAIN"]
        same_name = [f for f in main if _bare_name(f) == _bare_name({"name": hint, "version": ver})]
        pool = same_name or main
        newest = max(pool, key=lambda f: f["uploaded_timestamp"]) if pool else None
        if newest is None:
            r.update(status="check", latest=info.get("version", ""), note="no main file on Nexus")
            return r
        r.update(latest=newest.get("version") or info.get("version", ""),
                 uploaded=_date(newest["uploaded_timestamp"]), file_id=newest["file_id"],
                 file_name=newest.get("name", ""))
        made = installed_date(mod)
        if made is None:
            r.update(status="check", note="installed version isn't listed on Nexus")
        elif newest["uploaded_timestamp"] > made.timestamp():
            r.update(status="update", note=f"installed version isn't on this page; newest is {r['latest']}")
        else:
            r.update(status="ok", latest=ver,
                     note=f"your copy ({made:%Y-%m-%d}) is newer than Nexus's {newest.get('version')}")
    return r


def parse_mod_ref(text: str):
    """'2768', or a page URL like https://www.nexusmods.com/dragonsdogma2/mods/2768?tab=files
    -> 2768. None if there's no mod id in it."""
    text = text.strip()
    m = re.search(r"/mods/(\d+)", text)
    if m:
        return int(m.group(1))
    return int(text) if text.isdigit() else None


def installed_date(mod):
    """When the installed copy was made: set by hand (source_date), else from the archive name."""
    if mod.get("source_date"):
        d = dt.datetime.fromisoformat(mod["source_date"])
        return d if d.tzinfo else d.replace(tzinfo=dt.timezone.utc)
    nn = nexus_names.parse(Path(mod["archive"]).stem)
    return nn.date if nn else None


def check_all(st, game, progress=None):
    """Check every Nexus mod in the state. Returns {mod_id: result}, calls left today."""
    client = Client(game)
    cache, results = {}, {}
    mods = [(k, m) for k, m in st["mods"].items() if m.get("nexus_id")]
    for i, (k, m) in enumerate(mods, 1):
        if progress:
            progress(i, len(mods), state.display_name(m))
        nid = m["nexus_id"]
        try:
            if nid not in cache:
                info = client.get(nid)
                files = client.get(nid, "/files") if info.get("status") == "published" else {}
                cache[nid] = (info, files)
            results[k] = evaluate(m, *cache[nid])
            info = cache[nid][0]
            results[k].update(title=info.get("name") or "", summary=_plain(info.get("summary") or ""),
                              author=info.get("author") or "", picture_url=info.get("picture_url") or "")
            if results[k]["status"] == "update":       # one extra call, only for mods with an update
                try:
                    if ("cl", nid) not in cache:
                        cache[("cl", nid)] = client.get(nid, "/changelogs")
                    results[k]["whats_new"] = whats_new(cache[("cl", nid)], m["version"], results[k]["latest"])
                except NexusError:
                    pass
        except NexusError as e:
            if "401" in str(e):
                raise
            results[k] = {"status": "error", "latest": "", "note": str(e)}
        results[k]["nexus_id"] = nid
        results[k]["checked_version"] = m["version"]
    return results, client.remaining


def version_key(v: str):
    """Sortable form of a version: '6.2.10' > '6.2.9', 'v1.2.08' == '1.2.8', '0.6.9-markers' works."""
    v = (v or "").strip().lstrip("vV")
    return tuple((0, int(t)) if t.isdigit() else (1, t.lower()) for t in re.findall(r"\d+|[A-Za-z]+", v))


def whats_new(changelogs, installed: str, latest: str):
    """[[version, [lines]]] for every logged version newer than installed, up to latest,
    newest first. Nexus returns {version: [line, ...]}."""
    if not isinstance(changelogs, dict):
        return []
    lo, hi = version_key(installed), version_key(latest)
    out = []
    for ver, lines in changelogs.items():
        k = version_key(ver)
        if lo < k <= hi or (not lo and k == hi):
            clean = [re.sub(r"^\s*[-*•]\s*", "", _plain(str(x))) for x in (lines or [])]
            out.append([ver, [c for c in clean if c]])
    out.sort(key=lambda e: version_key(e[0]), reverse=True)
    return out


def _plain(text: str) -> str:
    """Nexus summaries can carry HTML entities, <br /> and BBCode."""
    import html
    text = re.sub(r"<br\s*/?>", "\n", text, flags=re.I)
    text = re.sub(r"\[/?[a-z]+(=[^\]]*)?\]", "", text, flags=re.I)
    return html.unescape(text).strip()


def picture(url: str, data_dir: Path, nexus_id) -> Path:
    """The mod's main Nexus picture, cached in data/images/. Plain public CDN download:
    no API key or anything else is sent."""
    if not url:
        return None
    ext = Path(url.split("?")[0]).suffix.lower() or ".jpg"
    if ext not in (".jpg", ".jpeg", ".png", ".gif", ".webp"):
        return None
    out = data_dir / "images" / f"nexus-{nexus_id}{ext}"
    if not out.exists():
        out.parent.mkdir(parents=True, exist_ok=True)
        req = urllib.request.Request(url, headers={"User-Agent": "CrankyModManager/1.0"})
        with urllib.request.urlopen(req, timeout=30) as r:
            data = r.read(8 << 20)              # 8 MB cap
        tmp = out.with_suffix(out.suffix + ".part")
        tmp.write_bytes(data)
        os.replace(tmp, out)
    return out


def files_url(game, nexus_id, file_id=None, mod_manager=False):
    """The mod's Files tab. With a file id, that file's download page: the Mod Manager
    Download one (nmm=1, which hands us an nxm link) or the manual one."""
    u = f"https://www.nexusmods.com/{game}/mods/{nexus_id}?tab=files"
    if file_id:
        u += f"&file_id={file_id}" + ("&nmm=1" if mod_manager else "")
    return u


def load_cache(data_dir: Path):
    f = data_dir / "nexus_cache.json"
    if f.exists():
        try:
            return json.loads(f.read_text(encoding="utf-8"))
        except ValueError:
            pass
    return {"checked": None, "results": {}}


def merge_cache(data_dir: Path, results, remaining=None):
    """Add/replace some mods' results (e.g. just-updated ones) without a full check."""
    cache = load_cache(data_dir)
    cache.setdefault("results", {}).update(results)
    if remaining is not None:
        cache["remaining"] = remaining
    data_dir.mkdir(parents=True, exist_ok=True)
    (data_dir / "nexus_cache.json").write_text(json.dumps(cache, indent=1), encoding="utf-8")


def save_cache(data_dir: Path, results, remaining):
    data_dir.mkdir(parents=True, exist_ok=True)
    (data_dir / "nexus_cache.json").write_text(json.dumps({
        "checked": dt.datetime.now().isoformat(timespec="seconds"),
        "remaining": remaining, "results": results}, indent=1), encoding="utf-8")
