"""Build Cranky ModManager.exe and the zip to give to other people.

    python tools/build_release.py            build the exe and dist/CrankyModManager-<version>.zip
    python tools/build_release.py --install  ...and put the exe into this ModManager folder too

The exe is built with PyInstaller (fetched by uv, nothing installed globally) as a folder:
"Cranky ModManager.exe" plus "_internal". Only the program goes in the zip: never data\\
(your mods, backups, Nexus cache), config.json, tests or these tools.
"""
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
NAME = "Cranky ModManager"
BUILD = Path(tempfile.gettempdir()) / "CrankyModManager-build"     # PyInstaller scratch, kept out of this folder
EXTRA = ["README.md", "install.ps1"]          # next to the exe in the zip


def version():
    v = re.search(r'__version__ = "([^"]+)"', (ROOT / "mm" / "__init__.py").read_text()).group(1)
    proj = re.search(r'^version = "([^"]+)"', (ROOT / "pyproject.toml").read_text(), re.M).group(1)
    if proj != v:
        sys.exit(f"Version mismatch: mm/__init__.py says {v}, pyproject.toml says {proj}")
    return v


def exe_running():
    r = subprocess.run(["tasklist", "/FI", f"IMAGENAME eq {NAME}.exe", "/FO", "CSV", "/NH"],
                       capture_output=True, text=True)
    return f"{NAME}.exe".lower() in r.stdout.lower()


def version_file(v):
    nums = [int(n) for n in re.findall(r"\d+", v)][:4]
    nums += [0] * (4 - len(nums))
    t = tuple(nums)
    f = BUILD / "version_info.txt"
    f.parent.mkdir(exist_ok=True)
    f.write_text(f"""VSVersionInfo(
  ffi=FixedFileInfo(filevers={t}, prodvers={t}),
  kids=[StringFileInfo([StringTable('040904B0', [
    StringStruct('FileDescription', '{NAME}'),
    StringStruct('ProductName', '{NAME}'),
    StringStruct('FileVersion', '{v}'),
    StringStruct('ProductVersion', '{v}'),
    StringStruct('InternalName', '{NAME}'),
    StringStruct('OriginalFilename', '{NAME}.exe')])]),
    VarFileInfo([VarStruct('Translation', [1033, 1200])])])
""", encoding="utf-8")
    return f


def build_exe(v):
    cmd = ["uv", "run", "--with", "pyinstaller", "pyinstaller", "--noconfirm", "--clean", "--windowed",
           "--name", NAME, "--distpath", str(BUILD / "dist"), "--workpath", str(BUILD / "work"),
           "--specpath", str(BUILD), "--version-file", str(version_file(v)),
           "--icon", str(ROOT / "assets" / "cranky.ico"),
           "--add-data", f"{ROOT / 'assets' / 'cranky.ico'};assets", str(ROOT / f"{NAME}.pyw")]
    print("Building the exe (PyInstaller)…")
    r = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
    if r.returncode:
        if "certificate" in (r.stderr or "").lower():
            r = subprocess.run(cmd[:1] + ["--native-tls"] + cmd[1:], cwd=ROOT, capture_output=True, text=True)
        if r.returncode:
            print(r.stdout[-3000:], r.stderr[-3000:])
            sys.exit("PyInstaller failed")
    out = BUILD / "dist" / NAME
    if not (out / f"{NAME}.exe").exists():
        sys.exit("PyInstaller finished but there's no exe")
    return out


def make_zip(app_dir, v):
    out = ROOT / "dist" / f"CrankyModManager-{v}.zip"
    out.parent.mkdir(exist_ok=True)
    n = 0
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for f in sorted(app_dir.rglob("*")):
            if f.is_file():
                z.write(f, f"{NAME}/{f.relative_to(app_dir).as_posix()}")
                n += 1
        for e in EXTRA:
            z.write(ROOT / e, f"{NAME}/{e}")
            n += 1
    print(f"{out}  ({n} files, {out.stat().st_size // 1024 // 1024} MB)")
    return out


def install_here(app_dir):
    """Put the exe and its _internal folder into this ModManager folder (data stays as it is)."""
    shutil.rmtree(ROOT / "_internal", ignore_errors=True)
    shutil.copytree(app_dir / "_internal", ROOT / "_internal")
    shutil.copy2(app_dir / f"{NAME}.exe", ROOT / f"{NAME}.exe")
    print(f"Installed: {ROOT / (NAME + '.exe')}")


def main():
    install = "--install" in sys.argv
    if install and exe_running():         # only replacing this folder's exe needs it closed
        sys.exit(f"{NAME}.exe is running. Close it first.")
    v = version()
    app = build_exe(v)
    make_zip(app, v)
    if install:
        install_here(app)


if __name__ == "__main__":
    main()
