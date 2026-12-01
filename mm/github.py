"""GitHub release checks and downloads: RE Framework's nightly builds
(github.com/praydog/REFramework-nightly) and mods released on GitHub (see known.py).

Only public, unauthenticated GitHub endpoints are used: the releases API (60 requests an
hour per IP, one per check) and the release asset download. Nothing about the user is sent.

A mod with a GitHub source has in state.json:
    "source": {"type": "github", "repo": "praydog/REFramework-nightly", "asset": "REFramework.zip"}
and its "version" is the nightly number ("01439"). Other GitHub mods have
    "source": {"type": "github", "repo": "owner/Mod", "asset": "Mod-*.zip"}   (* matches anything)
and an ordinary version ("2.17.0"); a release tagged v2.17.0 is version 2.17.0.
"""
import fnmatch
import datetime as dt
import json
import re
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

UA = {"User-Agent": "CrankyModManager/1.0", "Accept": "application/vnd.github+json"}
NIGHTLY_RX = re.compile(r"nightly-(\d+)", re.I)
MAX_DOWNLOAD = 200 << 20          # 200 MB cap


class GitHubError(Exception):
    pass


def releases_url(repo):
    return f"https://github.com/{repo}/releases"


def is_ref(src):
    """RE Framework itself: only its dinput8.dll is installed."""
    return (src.get("asset") or "").lower() == "reframework.zip"


def tag_version(tag):
    """'nightly-01451-abc' -> '01451', 'v2.17.0' -> '2.17.0'."""
    return nightly_number(tag) or re.sub(r"^[vV](?=\d)", "", tag or "")


def asset_matches(name, pattern):
    return fnmatch.fnmatch((name or "").lower(), (pattern or "*.zip").lower())


def nightly_number(text):
    m = NIGHTLY_RX.search(text or "")
    return m.group(1) if m else None


def _get(url):
    req = urllib.request.Request(url, headers=UA)
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        if e.code == 403:
            raise GitHubError("GitHub's hourly limit for checks was reached; try again later.") from e
        raise GitHubError(f"GitHub answered HTTP {e.code}") from e
    except urllib.error.URLError as e:
        raise GitHubError(f"Can't reach GitHub: {e.reason}") from e


def releases(repo, count=40):
    # GitHub lets caches keep this list for 60 s, so a check right after a release could miss
    # it. A unique extra parameter gets a fresh copy (GitHub ignores it).
    return _get(f"https://api.github.com/repos/{repo}/releases?per_page={count}&fresh={time.time_ns()}")


def tag_commit(tag):
    """nightly-01451-22c713cef9... -> 22c713cef9..."""
    m = re.search(r"nightly-\d+-([0-9a-f]{7,40})", tag or "", re.I)
    return m.group(1) if m else None


def code_repo(src):
    """Where the source code lives: praydog/REFramework-nightly -> praydog/REFramework."""
    return src.get("code_repo") or re.sub(r"-nightly$", "", src["repo"])


def commits_between(repo, old_sha, new_sha, limit=40):
    """First lines of the commits after old_sha up to new_sha, newest first."""
    data = _get(f"https://api.github.com/repos/{repo}/compare/{old_sha}...{new_sha}")
    lines = []
    for c in data.get("commits", []):
        msg = (c.get("commit", {}).get("message") or "").strip().splitlines()
        if msg and not msg[0].lower().startswith("merge "):
            lines.append(msg[0])
    lines.reverse()
    extra = max(0, len(lines) - limit)
    return lines[:limit] + ([f"…and {extra} more"] if extra else [])


def latest_release(repo, asset_name, rels=None):
    """Newest published release that has the asset. Returns a dict."""
    rels = rels if rels is not None else releases(repo, 10)
    for rel in rels:
        if rel.get("draft"):
            continue
        asset = next((a for a in rel.get("assets", []) if asset_matches(a["name"], asset_name)), None)
        if asset:
            return {
                "tag": rel["tag_name"],
                "number": tag_version(rel["tag_name"]),
                "asset_name": asset["name"],
                "date": rel["published_at"][:10],
                "url": asset["browser_download_url"],
                "size": asset["size"],
                "page": rel["html_url"],
            }
    raise GitHubError(f"No recent release of {repo} has {asset_name}")


def evaluate(mod, rel):
    """Compare an installed GitHub mod with the newest release (same shape as nexus results)."""
    src = mod["source"]
    r = {"status": "ok", "latest": rel["number"], "uploaded": rel["date"], "file_id": None,
         "file_name": src["asset"], "note": "", "nexus_id": 0, "checked_version": mod["version"],
         "github": rel, "summary": "", "author": "", "picture_url": "", "title": ""}
    mine, theirs = mod["version"], rel["number"]
    if mine.isdigit() and theirs.isdigit():
        newer = int(theirs) > int(mine)
    elif mine and re.match(r"\d", theirs):
        from .nexus import version_key
        newer = version_key(theirs) > version_key(mine)
    else:                                    # fall back to dates
        made = mod.get("source_date") or ""
        newer = rel["date"] > made
    if newer:
        r["status"] = "update"
    else:
        r["latest"] = mine
    return r


def check_all(st, progress=None):
    """{mod_id: result} for every mod with a GitHub source."""
    out = {}
    mods = [(k, m) for k, m in st["mods"].items() if (m.get("source") or {}).get("type") == "github"]
    for i, (k, m) in enumerate(mods, 1):
        if progress:
            progress(i, len(mods), m["name"])
        try:
            rels = releases(m["source"]["repo"])
            rel = latest_release(m["source"]["repo"], m["source"]["asset"], rels)
            out[k] = evaluate(m, rel)
            if out[k]["status"] == "update":
                out[k]["whats_new"] = _whats_new(m, rel, rels)
        except GitHubError as e:
            out[k] = {"status": "error", "latest": "", "note": str(e), "nexus_id": 0,
                      "checked_version": m["version"]}
    return out


def _whats_new(mod, rel, rels):
    """[[heading, [lines]]]: for nightlies the commits since the installed one, for other mods
    the release notes of every release newer than the installed version."""
    if not nightly_number(rel["tag"]):
        return release_notes(mod["version"], rel["number"], rels)
    mine = next((r["tag_name"] for r in rels if nightly_number(r["tag_name"]) == mod["version"]), None)
    old, new = tag_commit(mine), tag_commit(rel["tag"])
    if not (old and new):
        return [[rel["number"], ["(Your nightly is too old to compare; see the GitHub releases page.)"]]]
    try:
        lines = commits_between(code_repo(mod["source"]), old, new)
    except GitHubError:
        return []
    return [[f"{rel['number']} (changes since {mod['version']})", lines or ["(no code changes listed)"]]]


def release_notes(installed, latest, rels, max_lines=25):
    from .nexus import version_key
    lo, hi = version_key(installed), version_key(latest)
    out = []
    for r in rels:
        if r.get("draft"):
            continue
        v = tag_version(r.get("tag_name", ""))
        if not (lo < version_key(v) <= hi):
            continue
        lines = []
        for ln in (r.get("body") or "").splitlines():
            ln = re.sub(r"^\s*(?:[-*+]|#+)\s*", "", ln).replace("**", "").strip()
            if ln:
                lines.append(ln)
        if len(lines) > max_lines:
            lines = lines[:max_lines] + ["…more on the GitHub releases page"]
        out.append([v, lines])
    out.sort(key=lambda x: version_key(x[0]), reverse=True)
    return out


def download_name(mod, number):
    src = mod["source"]
    if is_ref(src) or "nightly" in src["repo"].lower():
        return f"{Path(src['asset']).stem}-nightly-{number}.zip"
    return f"{src['repo'].split('/')[-1]}-{number}.zip"       # Quartermaster-2.17.0.zip


def download(rel, mod, dest_dir: Path, progress=None) -> Path:
    """Download the release asset into dest_dir (the manager's own folder, not Downloads).
    Returns the path of a zip ready to install."""
    dest_dir.mkdir(parents=True, exist_ok=True)
    out = dest_dir / download_name(mod, rel["number"])
    if out.exists() and out.stat().st_size > 0:
        return out
    part = out.with_suffix(".part")
    req = urllib.request.Request(rel["url"], headers={"User-Agent": UA["User-Agent"]})
    try:
        with urllib.request.urlopen(req, timeout=60) as r, open(part, "wb") as w:
            total = int(r.headers.get("Content-Length") or rel.get("size") or 0)
            done = 0
            while True:
                chunk = r.read(1 << 16)
                if not chunk:
                    break
                done += len(chunk)
                if done > MAX_DOWNLOAD:
                    raise GitHubError("download is larger than expected; stopped")
                w.write(chunk)
                if progress and total:
                    progress(done, total)
    except urllib.error.URLError as e:
        part.unlink(missing_ok=True)
        raise GitHubError(f"Download failed: {e}") from e
    except Exception:
        part.unlink(missing_ok=True)
        raise
    if rel.get("size") and part.stat().st_size != rel["size"]:
        part.unlink(missing_ok=True)
        raise GitHubError("download was incomplete; try again")
    try:
        if is_ref(mod["source"]):
            _normalise_ref_zip(part, out)
        else:
            if not zipfile.is_zipfile(part):
                raise GitHubError("the download isn't a zip file; not installing it")
            part.replace(out)
    finally:
        part.unlink(missing_ok=True)
    return out


def _normalise_ref_zip(src: Path, out: Path):
    """Build a zip holding only dinput8.dll, at the top.

    REFramework's release notes say: unless you use VR, extract nothing but dinput8.dll
    into the game folder, or the game may become unstable and lose anti-aliasing. So every
    other file in the release (VR runtime, extras) is left out. If the release keeps the dll
    in per-game folders, the Dragon's Dogma 2 one is used."""
    with zipfile.ZipFile(src) as z:
        names = [n for n in z.namelist() if not n.endswith("/")]
        dlls = [n for n in names if n.replace("\\", "/").split("/")[-1].lower() == "dinput8.dll"]
        if not dlls:
            raise GitHubError("the release has no dinput8.dll; not installing it")

        def score(n):
            low = n.replace("\\", "/").lower()
            return ("/" not in low, "dd2" in low or "dragon" in low, -low.count("/"))
        best = max(dlls, key=score)
        if len(dlls) > 1 and not (score(best)[0] or score(best)[1]):
            raise GitHubError("the release has several dinput8.dll and none is marked for DD2")
        data = z.read(best)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as o:
        o.writestr("dinput8.dll", data)


def find_ready(mod, rel_number, dest_dir: Path):
    """A finished download of that release, if there is one."""
    f = dest_dir / download_name(mod, rel_number)
    return f if f.exists() and f.stat().st_size > 0 else None


def today():
    return dt.date.today().isoformat()
