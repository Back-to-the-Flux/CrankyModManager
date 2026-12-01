"""Mods that are released on GitHub rather than Nexus, so the manager can link them without
being told. A mod is matched by its name (from modinfo.ini) or its archive name, and then sits
under GitHub Mods with update checks against that repository's releases.

Mod authors can also put a line in modinfo.ini:
    github=owner/repo
and the manager links the mod to it when it's installed or taken over from Fluffy.
"""
import re

# repo: owner/name on GitHub.  asset: which release file to download (* = anything).
# names: what the mod has been called (old names too), matched ignoring case and punctuation.
KNOWN = [
    {"repo": "Back-to-the-Flux/Quartermaster", "asset": "Quartermaster-*.zip",
     "names": ["Hoarder Deluxe - Quartermaster", "Quartermaster",
               "Hoarder Deluxe - StorageStacker", "StorageStacker"]},
    {"repo": "Back-to-the-Flux/ItemShade", "asset": "ItemShade-*.zip",
     "names": ["Hoarder Deluxe - ItemShade", "ItemShade", "Hoarder Deluxe - EquipShade", "EquipShade"]},
    {"repo": "Back-to-the-Flux/GatherMarker", "asset": "GatherMarker-*.zip",
     "names": ["Hoarder Deluxe - GatherMarker", "GatherMarker"]},
]

REPO_RX = re.compile(r"^[A-Za-z0-9-]+/[A-Za-z0-9._-]+$")


def _simple(s):
    return "".join(ch for ch in (s or "").lower() if ch.isalnum())


def _strip_version(s):
    """'Hoarder Deluxe - ItemShade 2.0.2' / 'ItemShade-v2.0.2' -> the name alone."""
    return re.sub(r"[\s_-]*v?\d+(\.\d+)+[\w.-]*$", "", s or "").strip()


def source(repo, asset="*.zip"):
    return {"type": "github", "repo": repo, "asset": asset}


def parse_repo(text):
    """'https://github.com/owner/repo/releases' or 'owner/repo' -> 'owner/repo' (or None)."""
    t = (text or "").strip()
    m = re.search(r"github\.com/([^/\s]+)/([^/\s#?]+)", t, re.I)
    if m:
        repo = f"{m.group(1)}/{re.sub(r'[.]git$', '', m.group(2))}"
    else:
        repo = re.sub(r"[.]git$", "", t.strip("/"))
    return repo if REPO_RX.match(repo) else None


def find(name="", archive_stem="", info=None):
    """The GitHub source for a mod, or None. info: its modinfo.ini values."""
    repo = parse_repo((info or {}).get("github", ""))
    for k in KNOWN:
        if repo and repo.lower() == k["repo"].lower():
            return source(k["repo"], k["asset"])
    if repo:
        return source(repo)
    wanted = {_simple(_strip_version(name)), _simple(_strip_version(archive_stem))} - {""}
    for k in KNOWN:
        if wanted & {_simple(n) for n in k["names"]}:
            return source(k["repo"], k["asset"])
    return None


def link_known(st):
    """Give known GitHub mods that have no update source one. Returns the ids changed.
    Mods linked to Nexus are left alone."""
    changed = []
    for mid, m in st["mods"].items():
        if m.get("source") or m.get("nexus_id"):
            continue
        src = find(m.get("name", ""), (m.get("archive") or "").rsplit(".", 1)[0])
        if src:
            m["source"], m["kind"] = src, "github"
            changed.append(mid)
    return changed
