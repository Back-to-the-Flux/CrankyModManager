"""The manager's record of what it owns: data/state.json.

{
  "version": 1,
  "order": [mod_id, ...],              # priority, low -> high; a higher mod wins shared files
  "mods": {
    mod_id: {
      "name", "kind" (nexus|dev|local), "nexus_id", "version",
      "archive": file name in library/, "option_root": folder inside the archive,
      "enabled": bool, "added": iso time,
      "files": { key: {"path": game-relative path on disk, "entry": name in archive, "crc": int} }
    }
  },
  "files": {                           # every game file the manager has written
    key: {"path": ..., "stack": [mod_id, ...],   # owners, low -> high; last one is on disk
          "original": backup path or null}        # what was there before any mod, if anything
  }
}
"""
import json
import os
import re
import tempfile
from pathlib import Path

VERSION = 1


def empty():
    return {"version": VERSION, "order": [], "mods": {}, "files": {}}


def load(path: Path):
    if not path.exists():
        return None
    st = json.loads(path.read_text(encoding="utf-8"))
    if st.get("version") != VERSION:
        raise SystemExit(f"{path} has state version {st.get('version')}, expected {VERSION}")
    # Installed releases of your own mods used to be kind "dev"; they're Local Mods now
    # (flagged own), and the Development section lists unreleased project folders instead.
    for m in st["mods"].values():
        if m.get("kind") == "dev":
            m["kind"], m["own"] = "local", True
    return st


def save(st, path: Path):
    """Write atomically, keeping the previous copy as state.json.bak."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".state-", suffix=".json")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(st, f, indent=1, sort_keys=False)
    if path.exists():
        os.replace(path, path.with_suffix(".json.bak"))
    os.replace(tmp, path)


def slug(name: str, taken) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "mod"
    s, n = base, 2
    while s in taken:
        s, n = f"{base}-{n}", n + 1
    return s


_TRAILING_VERSION = re.compile(r"[\s_-]+v?\d+(?:\.\d+)+(?:[-.][A-Za-z0-9]+)*$", re.I)


def strip_version(name: str) -> str:
    """'Hoarder Deluxe - ItemShade 2.0.2' -> 'Hoarder Deluxe - ItemShade'. Any trailing dotted
    version goes, not just the installed one: names saved by Fluffy often carry an old one."""
    out = _TRAILING_VERSION.sub("", name or "").strip()
    return out or name


def display_name(mod) -> str:
    """Name without a trailing copy of the version ('PartyBox 0.10.7' -> 'PartyBox')."""
    name, ver = mod["name"], (mod.get("version") or "").strip()
    if ver:
        for v in {ver, ver.lstrip("vV")}:
            for sep in (" ", "_v", "_", " v", "-"):
                if name.lower().endswith((sep + v).lower()) and len(name) > len(sep + v):
                    return name[: -len(sep + v)].strip()
    return strip_version(name)


def find_mod(st, ref: str):
    """Look a mod up by id, exact name, or unique name fragment."""
    if ref in st["mods"]:
        return ref
    low = ref.lower()
    exact = [k for k, m in st["mods"].items() if m["name"].lower() == low]
    if len(exact) == 1:
        return exact[0]
    part = [k for k, m in st["mods"].items() if low in m["name"].lower() or low in k]
    if len(part) == 1:
        return part[0]
    if not part:
        raise SystemExit(f"No mod matches '{ref}'.")
    raise SystemExit(f"'{ref}' matches several mods: " + ", ".join(part))
