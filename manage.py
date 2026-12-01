"""Cranky ModManager, command line.

    python manage.py adopt [--yes]            take over what Fluffy installed (one time)
    python manage.py list
    python manage.py install <archive> [--option ROOT] [--replace MOD] [--name NAME] [--yes]
    python manage.py enable <mod> [--yes]
    python manage.py disable <mod> [--yes]
    python manage.py remove <mod> [--yes]
    python manage.py verify

Every command that changes files shows its plan first and only acts with --yes.
<mod> is the mod's id, its name, or a unique part of the name.
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from mm import adopt, config, ops  # noqa: E402


def show(plan, yes, mgr):
    print(plan.title)
    for n in plan.notes:
        print(f"  note: {n}")
    for s in plan.steps:
        print(f"  {s.op:16} {s.path}" + (f"  ({s.note})" if s.note else ""))
    print(f"Plan: {plan.summary()}")
    if not yes:
        print("Dry run. Add --yes to do it.")
        return
    if plan.steps and ops.game_running():
        sys.exit("Dragon's Dogma 2 is running. Close the game first.")
    mgr.apply(plan, log=lambda *_: None)
    print("Done.")


def cmd_adopt(cfg, a):
    if cfg["state_file"].exists():
        sys.exit(f"Already adopted: {cfg['state_file']} exists.")
    if not cfg["game_dir"] or not cfg["fluffy_installed_ini"] or not cfg["fluffy_installed_ini"].exists():
        sys.exit("Set game_dir and fluffy_game_dir in config.json first, or use the window's first-run setup.")
    rep = adopt.build(cfg)
    st, copies, skipped = adopt.to_state(rep, cfg)
    n_files = sum(len(m["files"]) for m in st["mods"].values())
    print(f"Adopt {len(st['mods'])} mods, {n_files} files from Fluffy.")
    for name, why in skipped:
        print(f"  skipped: {name}: {why}")
    print(f"  archives copied to {cfg['library_dir']}: {len(copies)}")
    print(f"  safety backup of reframework, natives, pak_mods, dinput8.dll and installed.ini first")
    if not a.yes:
        print("Dry run. Add --yes to do it.")
        return
    st, backup, _ = adopt.execute(cfg, rep, progress=lambda t: print("  " + t, end="\r"))
    print(f"\nSafety backup: {backup}")
    print(f"Done. State: {cfg['state_file']}")
    print("From now on, don't use Fluffy for this game.")


def cmd_nxm(cfg, a):
    from mm import nxm
    data = cfg["data_dir"]
    handler = Path(__file__).resolve().parent / "nxm_handler.pyw"
    if a.action == "on":
        nxm.register(handler, data)
        (data / "nxm-enabled").write_text("on", encoding="ascii")
        print("Nexus 'Mod Manager Download' links now open Cranky ModManager.")
        print(f"Other games' links go to: {nxm.previous(data) or '(nothing was registered before)'}")
    elif a.action == "off":
        (data / "nxm-enabled").unlink(missing_ok=True)
        prev = nxm.unregister(data)
        print(f"Restored the previous handler: {prev}" if prev else "Removed the nxm registration.")
    cur = nxm.read_command()
    print(f"Current nxm handler: {cur or '(none)'}")
    print("  -> Cranky ModManager" if nxm.is_ours(cur or "") else "  -> not Cranky ModManager")


def cmd_list(cfg, a):
    mgr = ops.Manager(cfg)
    st = mgr.require_state()
    for i, mid in enumerate(st["order"], 1):
        m = st["mods"][mid]
        flag = "on " if m["enabled"] else "off"
        nx = f"nexus {m['nexus_id']}" if m["nexus_id"] else m["kind"]
        print(f"{i:3}. [{flag}] {m['name']}  {m['version']}  ({nx}, {len(m['files'])} files)  id={mid}")


def cmd_verify(cfg, a):
    probs = ops.Manager(cfg).verify()
    if not probs:
        print("All managed files are in place and unchanged.")
    for kind, path, who in probs:
        print(f"  {kind:8} {path}  ({who})")


def main():
    # Plan titles contain → and mod names can contain anything; never crash on a narrow console.
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="replace")
        except (AttributeError, ValueError):
            pass
    cfg = config.load()
    p = argparse.ArgumentParser(description="Cranky ModManager")
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("adopt"); s.add_argument("--yes", action="store_true")
    sub.add_parser("list")
    sub.add_parser("verify")
    s = sub.add_parser("install"); s.add_argument("archive", type=Path)
    s.add_argument("--option"); s.add_argument("--replace"); s.add_argument("--name")
    s.add_argument("--yes", action="store_true")
    s = sub.add_parser("link", help="link a mod to its Nexus page")
    s.add_argument("mod"); s.add_argument("nexus", help="Nexus mod id or page URL (0 to unlink)")
    s.add_argument("--version"); s.add_argument("--date", help="when the installed copy was made, YYYY-MM-DD")
    s = sub.add_parser("github", help="update a mod from GitHub releases instead of Nexus")
    s.add_argument("mod"); s.add_argument("repo", help="owner/name, e.g. praydog/REFramework-nightly")
    s.add_argument("--asset", default="*.zip", help="release file to use, * matches anything (RE Framework: REFramework.zip)")
    s.add_argument("--version"); s.add_argument("--date")
    s = sub.add_parser("nxm", help="handle Nexus 'Mod Manager Download' links (on/off/status)")
    s.add_argument("action", choices=["on", "off", "status"])
    for c in ("enable", "disable", "remove"):
        s = sub.add_parser(c); s.add_argument("mod"); s.add_argument("--yes", action="store_true")
    a = p.parse_args()

    if a.cmd == "adopt":
        return cmd_adopt(cfg, a)
    if a.cmd == "list":
        return cmd_list(cfg, a)
    if a.cmd == "verify":
        return cmd_verify(cfg, a)
    if a.cmd == "nxm":
        return cmd_nxm(cfg, a)
    if a.cmd == "github":
        mid = ops.Manager(cfg).set_github(a.mod, a.repo, a.asset, a.version, a.date)
        print(f"{mid} now updates from GitHub {a.repo} ({a.asset}).")
        return
    if a.cmd == "link":
        from mm import nexus
        nid = nexus.parse_mod_ref(a.nexus)
        if nid is None:
            sys.exit(f"Can't find a mod id in '{a.nexus}'")
        mid = ops.Manager(cfg).set_nexus(a.mod, nid, a.version, a.date)
        print(f"Linked {mid} to Nexus mod {nid}.")
        return
    mgr = ops.Manager(cfg)
    if a.cmd == "install":
        plan = mgr.plan_install(a.archive, a.option, a.replace, a.name)
    else:
        plan = getattr(mgr, f"plan_{a.cmd}")(a.mod)
    show(plan, a.yes, mgr)


if __name__ == "__main__":
    main()
