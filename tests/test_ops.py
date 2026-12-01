"""End-to-end tests in a throwaway fake game folder. Never touches the real game.

    python -I tests\\test_ops.py      (from ModManager)
"""
import json
import os
import shutil
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from mm import adopt, config, devmods, ops, state  # noqa: E402


def make_zip(path: Path, files: dict):
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w") as z:
        for name, data in files.items():
            z.writestr(name, data)
    return path


class FakeSetup(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="mmtest-"))
        self.game = self.tmp / "game"
        self.fluffy = self.game / "Games" / "DragonsDogma2"
        self.dev = self.tmp / "dev"
        self.data = self.tmp / "data"
        for d in (self.game / "reframework/autorun", self.game / "natives", self.game / "pak_mods",
                  self.fluffy / "Mods", self.dev / "MyDevMod"):
            d.mkdir(parents=True)
        (self.dev / "MyDevMod" / "modinfo.ini").write_text("name=MyDevMod\n")

        # Fluffy installed mod A: a script, a natives file, and a loose pak.
        self.a_zip = make_zip(self.fluffy / "Mods" / "ModA 100 1.0 2026-11-01T10-00Z abc.zip", {
            "modinfo.ini": "name=Mod A\nversion=1.0\n",
            "readme.txt": "skip me",
            "reframework/autorun/ModA.lua": "-- A v1",
            "natives/stm/shared.tex": "A's texture",
            "ModA.pak": "PAKA",
        })
        (self.game / "reframework/autorun/ModA.lua").write_text("-- A v1")
        (self.game / "natives/stm").mkdir()
        (self.game / "natives/stm/shared.tex").write_text("A's texture")
        (self.game / "pak_mods/x0001-ModA.pak").write_text("PAKA")
        (self.fluffy / "installed.ini").write_bytes((
            "GameInstallService=Steam\r\n"
            "[ModA 100 1.0 2026-11-01T10-00Z abc]\r\nModName=Mod A\r\ninstalltype=normal\r\n"
            "file=reframework/autorun/ModA.lua\r\nfile=natives\\stm\\shared.tex\r\n"
            "file=pak_mods\\x0001-ModA.pak\r\n").encode())

        # A file no mod manages, which mod B will overwrite.
        (self.game / "reframework/autorun/loose.lua").write_text("hand-copied")

        cfg_file = self.tmp / "config.json"
        cfg_file.write_text(json.dumps({
            "game_dir": str(self.game), "fluffy_game_dir": str(self.fluffy),
            "dev_dir": str(self.dev), "data_dir": str(self.data)}))
        os.environ["MM_CONFIG"] = str(cfg_file)
        self.cfg = config.load()

    def tearDown(self):
        os.environ.pop("MM_CONFIG", None)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def adopt(self):
        rep = adopt.build(self.cfg)
        st, copies, skipped = adopt.to_state(rep, self.cfg)
        self.assertEqual(skipped, [])
        self.cfg["library_dir"].mkdir(parents=True)
        for s, d in copies:
            shutil.copy2(s, d)
        state.save(st, self.cfg["state_file"])
        return ops.Manager(self.cfg)

    def read(self, rel):
        return (self.game / rel).read_text()

    def run_plan(self, mgr, plan):
        mgr.apply(plan, log=lambda *_: None)
        return ops.Manager(self.cfg)       # fresh load, like a new run of the tool


class Tests(FakeSetup):
    def test_adopt_matches_everything(self):
        mgr = self.adopt()
        self.assertEqual(mgr.verify(), [])
        mod = mgr.st["mods"]["mod-a"]
        self.assertEqual(mod["version"], "1.0")
        self.assertEqual(mod["nexus_id"], 100)
        self.assertEqual(len(mod["files"]), 3)          # readme.txt and modinfo.ini skipped

    def test_conflict_stack_and_originals(self):
        mgr = self.adopt()
        b = make_zip(self.tmp / "dl" / "ModB-200-2-0-1790000000.zip", {
            "natives/stm/shared.tex": "B's texture",
            "reframework/autorun/loose.lua": "B's loose",
            "reframework/autorun/ModB/core.lua": "-- B",
        })
        plan = mgr.plan_install(b)
        ops_by_path = {s.path: s.op for s in plan.steps}
        self.assertEqual(ops_by_path["reframework/autorun/loose.lua"], "write")
        self.assertTrue(any(s.op == "backup_original" for s in plan.steps))
        self.assertTrue(any("overrides Mod A" in n for n in plan.notes))
        mgr = self.run_plan(mgr, plan)
        self.assertEqual(self.read("natives/stm/shared.tex"), "B's texture")
        self.assertEqual(self.read("reframework/autorun/loose.lua"), "B's loose")
        self.assertEqual(mgr.verify(), [])

        # Disabling B gives A's texture back and restores the hand-copied file.
        mgr = self.run_plan(mgr, mgr.plan_disable("ModB"))
        self.assertEqual(self.read("natives/stm/shared.tex"), "A's texture")
        self.assertEqual(self.read("reframework/autorun/loose.lua"), "hand-copied")
        self.assertFalse((self.game / "reframework/autorun/ModB").exists())   # empty dir pruned
        self.assertTrue((self.game / "reframework/autorun").exists())          # protected dir kept
        self.assertEqual(mgr.verify(), [])

        # Re-enabling B puts it back on top (it's later in the order).
        mgr = self.run_plan(mgr, mgr.plan_enable("ModB"))
        self.assertEqual(self.read("natives/stm/shared.tex"), "B's texture")

        # Removing B deletes its library archive and restores again.
        lib_b = self.cfg["library_dir"] / b.name
        self.assertTrue(lib_b.exists())
        mgr = self.run_plan(mgr, mgr.plan_remove("ModB"))
        self.assertFalse(lib_b.exists())
        self.assertEqual(self.read("reframework/autorun/loose.lua"), "hand-copied")
        self.assertNotIn("modb", " ".join(mgr.st["mods"]))
        self.assertEqual(mgr.verify(), [])

    def test_lower_priority_mod_does_not_overwrite(self):
        mgr = self.adopt()
        b = make_zip(self.tmp / "dl" / "ModB.zip", {"natives/stm/shared.tex": "B's texture"})
        mgr = self.run_plan(mgr, mgr.plan_install(b))
        mgr = self.run_plan(mgr, mgr.plan_disable("Mod A"))
        self.assertEqual(self.read("natives/stm/shared.tex"), "B's texture")
        plan = mgr.plan_enable("Mod A")       # A is lower in the order than B
        self.assertFalse(any(s.path == "natives/stm/shared.tex" for s in plan.steps))
        self.assertTrue(any("ModB has higher priority" in n for n in plan.notes))
        mgr = self.run_plan(mgr, plan)
        self.assertEqual(self.read("natives/stm/shared.tex"), "B's texture")
        self.assertEqual(self.read("reframework/autorun/ModA.lua"), "-- A v1")

    def test_edited_file_is_saved_before_removal(self):
        mgr = self.adopt()
        (self.game / "reframework/autorun/ModA.lua").write_text("-- A v1, my settings")
        self.assertEqual([p[0] for p in mgr.verify()], ["edited"])
        plan = mgr.plan_disable("Mod A")
        self.assertTrue(any(s.op == "save_edited" for s in plan.steps))
        mgr = self.run_plan(mgr, plan)
        self.assertFalse((self.game / "reframework/autorun/ModA.lua").exists())
        saved = list((self.cfg["backup_dir"] / "edited").rglob("ModA.lua"))
        self.assertEqual(len(saved), 1)
        self.assertEqual(saved[0].read_text(), "-- A v1, my settings")

    def test_pak_numbering(self):
        mgr = self.adopt()
        c = make_zip(self.tmp / "dl" / "ModC.zip", {"Cool Thing.pak": "PAKC"})
        mgr = self.run_plan(mgr, mgr.plan_install(c))
        self.assertEqual((self.game / "pak_mods/x0002-CoolThing.pak").read_text(), "PAKC")
        # A keeps x0001 across a disable/enable.
        mgr = self.run_plan(mgr, mgr.plan_disable("Mod A"))
        self.assertFalse((self.game / "pak_mods/x0001-ModA.pak").exists())
        mgr = self.run_plan(mgr, mgr.plan_enable("Mod A"))
        self.assertEqual((self.game / "pak_mods/x0001-ModA.pak").read_text(), "PAKA")
        self.assertEqual(mgr.verify(), [])

    def test_replace_keeps_order_and_swaps_files(self):
        mgr = self.adopt()
        b = make_zip(self.tmp / "dl" / "ModB.zip", {"natives/stm/shared.tex": "B's texture"})
        mgr = self.run_plan(mgr, mgr.plan_install(b))
        a2 = make_zip(self.tmp / "dl" / "ModA 100 1.1 2026-11-20T10-00Z def.zip", {
            "modinfo.ini": "name=Mod A\nversion=1.1\n",
            "reframework/autorun/ModA.lua": "-- A v2",
            "natives/stm/shared.tex": "A2 texture",
            "ModA.pak": "PAKA2",
        })
        plan = mgr.plan_install(a2, replace="Mod A")
        self.assertEqual(plan.title, "Update Mod A: 1.0 → 1.1")
        mgr = self.run_plan(mgr, plan)
        self.assertEqual(mgr.st["order"][0], "mod-a")            # same slot, below B
        self.assertEqual(mgr.st["mods"]["mod-a"]["version"], "1.1")
        self.assertEqual(self.read("reframework/autorun/ModA.lua"), "-- A v2")
        self.assertEqual(self.read("natives/stm/shared.tex"), "B's texture")   # B still wins
        self.assertEqual([p.name for p in (self.game / "pak_mods").glob("*.pak")], ["x0001-ModA.pak"])
        self.assertEqual((self.game / "pak_mods/x0001-ModA.pak").read_text(), "PAKA2")
        self.assertFalse((self.cfg["library_dir"] / self.a_zip.name).exists())  # old archive gone
        self.assertEqual(mgr.verify(), [])

    def test_options_must_be_chosen(self):
        mgr = self.adopt()
        d = make_zip(self.tmp / "dl" / "Music.zip", {
            "Loud/modinfo.ini": "name=Music Loud\n", "Loud/natives/stm/m.bnk": "loud",
            "Quiet/modinfo.ini": "name=Music Quiet\n", "Quiet/natives/stm/m.bnk": "quiet",
        })
        with self.assertRaises(SystemExit) as e:
            mgr.plan_install(d)
        self.assertIn("several install options", str(e.exception))
        mgr = self.run_plan(mgr, mgr.plan_install(d, option="Quiet"))
        self.assertEqual(self.read("natives/stm/m.bnk"), "quiet")
        self.assertEqual(mgr.st["mods"]["music-quiet"]["option_root"], "Quiet")

    def test_move_changes_winner(self):
        mgr = self.adopt()
        b = make_zip(self.tmp / "dl" / "ModB.zip", {"natives/stm/shared.tex": "B's texture"})
        mgr = self.run_plan(mgr, mgr.plan_install(b))
        self.assertEqual(self.read("natives/stm/shared.tex"), "B's texture")
        mgr = self.run_plan(mgr, mgr.plan_move("Mod A", 1))         # A above B
        self.assertEqual(mgr.st["order"], ["modb", "mod-a"])
        self.assertEqual(self.read("natives/stm/shared.tex"), "A's texture")
        self.assertEqual(mgr.verify(), [])
        self.assertEqual(mgr.conflicts("modb"), [("natives/stm/shared.tex", "mod-a", ["mod-a"])])
        # Disabling the winner now falls back to B.
        mgr = self.run_plan(mgr, mgr.plan_disable("Mod A"))
        self.assertEqual(self.read("natives/stm/shared.tex"), "B's texture")

    def test_display_name(self):
        self.assertEqual(state.display_name({"name": "PartyBox 0.10.7", "version": "0.10.7"}), "PartyBox")
        self.assertEqual(state.display_name({"name": "WilsDamageNumbers_v1.1.2", "version": "1.1.2"}),
                         "WilsDamageNumbers")
        self.assertEqual(state.display_name({"name": "Hoarder Deluxe - ItemShade 2.0.2", "version": "2.0.2"}),
                         "Hoarder Deluxe - ItemShade")
        self.assertEqual(state.display_name({"name": "Bestiary", "version": "2.8.17"}), "Bestiary")

    def test_install_7z(self):
        import subprocess
        mgr = self.adopt()
        src = self.tmp / "src7"
        (src / "reframework/autorun").mkdir(parents=True)
        (src / "reframework/autorun/Seven.lua").write_text("-- from 7z")
        (src / "readme.txt").write_text("skip")
        dl = self.tmp / "dl"
        dl.mkdir(exist_ok=True)
        z7 = dl / "Seven-300-1-0-1790000000.7z"
        subprocess.run(["tar", "-C", str(src), "--format", "7zip", "-cf", str(z7), "reframework", "readme.txt"],
                       check=True)
        plan = mgr.plan_install(z7)
        self.assertEqual(plan.new_state["mods"]["seven"]["archive"], "Seven-300-1-0-1790000000.zip")
        self.assertEqual(plan.new_state["mods"]["seven"]["nexus_id"], 300)
        mgr = self.run_plan(mgr, plan)
        self.assertEqual(self.read("reframework/autorun/Seven.lua"), "-- from 7z")
        self.assertTrue((self.cfg["library_dir"] / "Seven-300-1-0-1790000000.zip").exists())
        self.assertEqual(list((self.data / "tmp").glob("*")), [])      # converted copy moved, temp cleaned
        self.assertEqual(mgr.verify(), [])

    def test_nexus_evaluate(self):
        from mm import nexus
        mod = {"name": "Bestiary", "version": "2.8.17", "archive": "Bestiary 1196 2.8.17 2026-11-10T01-30Z x.zip"}
        info = {"status": "published", "version": "2.8.18"}
        files = {"files": [
            {"file_id": 1, "name": "Bestiary", "version": "2.8.17", "category_name": "OLD_VERSION", "uploaded_timestamp": 100},
            {"file_id": 2, "name": "Bestiary", "version": "2.8.18", "category_name": "MAIN", "uploaded_timestamp": 200},
            {"file_id": 3, "name": "Bestiary", "version": "2.7.3", "category_name": "ARCHIVED", "uploaded_timestamp": 50}],
            "file_updates": [{"old_file_id": 1, "new_file_id": 2, "uploaded_timestamp": 200},
                             {"old_file_id": 2, "new_file_id": 3, "uploaded_timestamp": 50}]}   # backwards link
        r = nexus.evaluate(mod, info, files)
        self.assertEqual((r["status"], r["latest"], r["file_id"]), ("update", "2.8.18", 2))
        mod["version"] = "2.8.18"
        self.assertEqual(nexus.evaluate(mod, info, files)["status"], "ok")
        self.assertEqual(nexus.evaluate(mod, {"status": "wastebinned"}, {})["status"], "gone")
        # Dropping the version from a file's name isn't a rename; a new subtitle is.
        self.assertEqual(nexus._bare_name({"name": "Mixed Area Music 1.6", "version": "1.6"}),
                         nexus._bare_name({"name": "Mixed Area Music", "version": "2.3"}))
        self.assertNotEqual(
            nexus._bare_name({"name": "DD2 Map - Markers Only 0.6.8 - Chest Marker Update", "version": "0.6.8-markers"}),
            nexus._bare_name({"name": "DD2 Map - Markers Only 0.6.9 - World Map Zoom", "version": "0.6.9-markers"}))

    def test_nexus_archived_without_successor(self):
        from mm import nexus
        mod = {"name": "Mixed Battle Music (Fitting)", "version": "2.3",
               "archive": "Mixed Battle Music Fitting (Recommended) 2566 2.3 2026-11-30T02-07Z x.zip"}
        info = {"status": "published", "version": "2.3"}
        files = {"files": [
            {"file_id": 10, "name": "Mixed Battle Music Fitting (Recommended)", "version": "2.3",
             "category_name": "ARCHIVED", "uploaded_timestamp": 300},
            {"file_id": 11, "name": "Mixed Battle Music DD1 Add On", "version": "2.2",
             "category_name": "OPTIONAL", "uploaded_timestamp": 200}], "file_updates": []}
        r = nexus.evaluate(mod, info, files)          # archived, nothing newer: not an update
        self.assertEqual((r["status"], r["latest"]), ("ok", "2.3"))
        self.assertIn("archived", r["note"])
        files["files"].append({"file_id": 12, "name": "Mixed Battle Music Fitting (Recommended)", "version": "2.4",
                               "category_name": "MAIN", "uploaded_timestamp": 400})
        r = nexus.evaluate(mod, info, files)          # a newer main file appears: that's the update
        self.assertEqual((r["status"], r["latest"], r["file_id"]), ("update", "2.4", 12))

    def test_nexus_date_fallback(self):
        from mm import nexus
        info = {"status": "published", "version": "3.0.2"}
        files = {"files": [
            {"file_id": 1, "name": "DD2WorldHUD", "version": "2.8", "category_name": "ARCHIVED", "uploaded_timestamp": 1795000000},
            {"file_id": 4, "name": "DD2WorldHUD", "version": "3.0.2", "category_name": "MAIN", "uploaded_timestamp": 1795900000}],
            "file_updates": []}
        # Installed 2.0 from the old page, downloaded before 3.0.2 was uploaded -> update.
        hud = {"name": "DD2WorldHUD", "version": "2.0", "archive": "DD2WorldHUD 2321 2.0 2026-11-14T01-34Z x.zip"}
        r = nexus.evaluate(hud, info, files)
        self.assertEqual((r["status"], r["latest"], r["file_id"]), ("update", "3.0.2", 4))
        # A GitHub build made after Nexus's newest upload -> up to date.
        ref = {"name": "RE Framework", "version": "nightly 2026-11-12", "archive": "RE Framework.zip",
               "source_date": "2026-11-12"}
        info8 = {"status": "published", "version": "01422"}
        files8 = {"files": [{"file_id": 8118, "name": "REFramework", "version": "01422",
                             "category_name": "MAIN", "uploaded_timestamp": 1789300000}], "file_updates": []}
        r = nexus.evaluate(ref, info8, files8)
        self.assertEqual(r["status"], "ok")
        self.assertIn("newer than Nexus", r["note"])
        # ...and once Nexus gets a newer build, it's an update.
        files8["files"].append({"file_id": 9000, "name": "REFramework", "version": "01500",
                                "category_name": "MAIN", "uploaded_timestamp": 1796000000})
        self.assertEqual(nexus.evaluate(ref, info8, files8)["status"], "update")
        # No date known -> can't tell.
        self.assertEqual(nexus.evaluate(dict(ref, source_date=None), info8, files8)["status"], "check")
        self.assertEqual(nexus.parse_mod_ref("https://www.nexusmods.com/dragonsdogma2/mods/2768?tab=files&file_id=14006"), 2768)
        self.assertEqual(nexus.parse_mod_ref("8"), 8)

    def test_set_nexus_moves_section(self):
        mgr = self.adopt()
        b = make_zip(self.tmp / "dl" / "Tool.zip", {"reframework/autorun/t.lua": "x"})
        mgr = self.run_plan(mgr, mgr.plan_install(b))
        self.assertEqual(mgr.st["mods"]["tool"]["kind"], "local")
        mgr.set_nexus("tool", 8, version="nightly 2026-11-12", source_date="2026-11-12")
        st = ops.Manager(self.cfg).st
        self.assertEqual((st["mods"]["tool"]["kind"], st["mods"]["tool"]["nexus_id"]), ("nexus", 8))
        self.assertEqual(st["mods"]["tool"]["source_date"], "2026-11-12")

    def test_github_evaluate(self):
        from mm import github
        mod = {"name": "RE Framework", "version": "01439", "source_date": "2026-11-12",
               "source": {"type": "github", "repo": "praydog/REFramework-nightly", "asset": "REFramework.zip"}}
        rel = {"tag": "nightly-01451-22c7", "number": "01451", "date": "2026-11-23", "url": "u", "size": 1}
        r = github.evaluate(mod, rel)
        self.assertEqual((r["status"], r["latest"]), ("update", "01451"))
        self.assertEqual(github.evaluate(dict(mod, version="01451"), rel)["status"], "ok")
        self.assertEqual(github.nightly_number("nightly-01439-c38d1fec"), "01439")
        self.assertEqual(github.download_name(mod, "01451"), "REFramework-nightly-01451.zip")

    def test_github_zip_layouts(self):
        from mm import github
        out = self.tmp / "out.zip"
        # Only dinput8.dll is ever installed (REFramework's notes: VR files destabilise non-VR games).
        src = make_zip(self.tmp / "a.zip", {"dinput8.dll": "DLL", "openvr_api.dll": "VR",
                                             "reframework/plugins/p.dll": "P"})
        github._normalise_ref_zip(src, out)
        z = zipfile.ZipFile(out)
        self.assertEqual(z.namelist(), ["dinput8.dll"])
        self.assertEqual(z.read("dinput8.dll"), b"DLL")
        z.close(); out.unlink()
        # Per-game folders: take the DD2 one.
        src = make_zip(self.tmp / "b.zip", {"RE2/dinput8.dll": "re2", "DD2/dinput8.dll": "dd2",
                                             "DD2/reframework/x.txt": "x", "README.md": "r"})
        github._normalise_ref_zip(src, out)
        z = zipfile.ZipFile(out)
        self.assertEqual(z.namelist(), ["dinput8.dll"])
        self.assertEqual(z.read("dinput8.dll"), b"dd2")
        z.close(); out.unlink()
        # Several dlls and none for DD2: refuse rather than guess.
        src = make_zip(self.tmp / "c.zip", {"RE2/dinput8.dll": "a", "MHWilds/dinput8.dll": "b"})
        with self.assertRaises(github.GitHubError):
            github._normalise_ref_zip(src, out)
        # No dinput8.dll at all: refuse.
        src = make_zip(self.tmp / "d.zip", {"readme.md": "x"})
        with self.assertRaises(github.GitHubError):
            github._normalise_ref_zip(src, out)

    def test_github_update_keeps_core(self):
        mgr = self.adopt()
        ref = make_zip(self.tmp / "dl" / "RE Framework.zip", {"dinput8.dll": "old dll"})
        mgr = self.run_plan(mgr, mgr.plan_install(ref))
        mgr.set_github("RE Framework", "praydog/REFramework-nightly", "REFramework.zip", "01439", "2026-11-12")
        mgr = ops.Manager(self.cfg)
        new = make_zip(self.data / "downloads" / "REFramework-nightly-01451.zip", {"dinput8.dll": "new dll"})
        plan = mgr.plan_install(new, replace="re-framework",
                                meta={"version": "01451", "source_date": "2026-11-23"})
        mgr = self.run_plan(mgr, plan)
        m = mgr.st["mods"]["re-framework"]
        self.assertEqual((m["kind"], m["version"], m["name"], m["source"]["type"]),
                         ("core", "01451", "RE Framework", "github"))
        self.assertEqual(self.read("dinput8.dll"), "new dll")
        self.assertEqual(mgr.verify(), [])

    def test_dev_mod_kind(self):
        mgr = self.adopt()
        z = make_zip(self.tmp / "dl" / "MyDevMod-1.0.0.zip", {"modinfo.ini": "name=My Dev\n",
                                                              "reframework/autorun/Dev.lua": "x"})
        mgr = self.run_plan(mgr, mgr.plan_install(z))
        self.assertEqual((mgr.st["mods"]["my-dev"]["kind"], mgr.st["mods"]["my-dev"]["own"]), ("local", True))

    def test_dev_projects(self):
        from mm import devmods
        mgr = self.adopt()
        # MyDevMod has no files yet; give it one and a second project; release a third.
        (self.dev / "MyDevMod/reframework/autorun").mkdir(parents=True)
        (self.dev / "MyDevMod/reframework/autorun/HoarderDeluxe_MyDevMod.lua").write_text("v2")
        for name in ("Shipped", "Fresh"):
            (self.dev / name / "reframework/autorun").mkdir(parents=True)
            (self.dev / name / "modinfo.ini").write_text(f"name=Hoarder Deluxe - {name}\nversion=0.1.0\n")
            (self.dev / name / f"reframework/autorun/HoarderDeluxe_{name}.lua").write_text("src")
        rel = make_zip(self.tmp / "dl" / "Shipped-0.1.0.zip", {"reframework/autorun/HoarderDeluxe_Shipped.lua": "src"})
        mgr = self.run_plan(mgr, mgr.plan_install(rel))
        (self.game / "reframework/autorun/HoarderDeluxe_MyDevMod.lua").write_text("v1")   # deployed, then edited
        got = {p.folder.name: p.status for p in devmods.projects(self.cfg, mgr.st)}
        self.assertEqual(got, {"MyDevMod": "Out of date", "Fresh": "Not deployed"})       # Shipped is a Local Mod
        (self.game / "reframework/autorun/HoarderDeluxe_MyDevMod.lua").write_text("v2")
        self.assertEqual({p.folder.name: p.status for p in devmods.projects(self.cfg, mgr.st)}["MyDevMod"], "Deployed")

    def test_uninstall_and_reinstall_all(self):
        mgr = self.adopt()
        b = make_zip(self.tmp / "dl" / "ModB.zip", {"natives/stm/shared.tex": "B's texture",
                                                     "reframework/autorun/loose.lua": "B's loose"})
        c = make_zip(self.tmp / "dl" / "ModC.zip", {"reframework/autorun/C.lua": "c"})
        mgr = self.run_plan(mgr, mgr.plan_install(b))
        mgr = self.run_plan(mgr, mgr.plan_install(c))
        mgr = self.run_plan(mgr, mgr.plan_disable("ModC"))       # C was off before: must stay off
        (self.game / "reframework/autorun/ModA.lua").write_text("-- A v1, my settings")   # your edit
        mgr = self.run_plan(mgr, mgr.plan_uninstall_all())
        self.assertFalse(any(m["enabled"] for m in mgr.st["mods"].values()))
        self.assertFalse((self.game / "natives/stm/shared.tex").exists())
        self.assertFalse((self.game / "reframework/autorun/ModA.lua").exists())
        self.assertEqual(self.read("reframework/autorun/loose.lua"), "hand-copied")   # original back
        self.assertEqual(list((self.game / "pak_mods").glob("*.pak")), [])
        self.assertEqual(mgr.st["files"], {})
        self.assertEqual(mgr.st["uninstalled_all"], ["mod-a", "modb"])

        mgr = self.run_plan(mgr, mgr.plan_reinstall_all())
        self.assertTrue(mgr.st["mods"]["mod-a"]["enabled"] and mgr.st["mods"]["modb"]["enabled"])
        self.assertFalse(mgr.st["mods"]["modc"]["enabled"])
        self.assertEqual(self.read("natives/stm/shared.tex"), "B's texture")         # B still wins
        self.assertEqual(self.read("reframework/autorun/loose.lua"), "B's loose")
        self.assertTrue((self.game / "pak_mods/x0001-ModA.pak").exists())
        self.assertNotIn("uninstalled_all", mgr.st)
        self.assertNotIn("uninstalled_edited", mgr.st)
        self.assertEqual(self.read("reframework/autorun/ModA.lua"), "-- A v1, my settings")   # edit kept
        self.assertEqual(mgr.verify(), [("edited", "reframework/autorun/ModA.lua", "Mod A")])

    def test_nxm_parse_and_forward(self):
        from mm import nxm
        link = nxm.parse("nxm://dragonsdogma2/mods/1196/files/13524?key=abc&expires=1764500000&user_id=42")
        self.assertEqual((link.game, link.mod_id, link.file_id, link.key, link.expires),
                         ("dragonsdogma2", 1196, 13524, "abc", "1764500000"))
        self.assertEqual(nxm.parse("nxm://skyrimspecialedition/mods/266/files/1000?key=k&expires=1").game,
                         "skyrimspecialedition")
        with self.assertRaises(nxm.NxmError):
            nxm.parse("https://www.nexusmods.com/dragonsdogma2/mods/1196")
        url = "nxm://skyrimspecialedition/mods/266/files/1000?key=k&expires=1"
        self.assertEqual(nxm.forward_command('"D:\\Vortex\\Vortex.exe" -d "%1"', url),
                         f'"D:\\Vortex\\Vortex.exe" -d "{url}"')
        from mm import nexus
        self.assertEqual(nexus.files_url("dragonsdogma2", 1079, 13918, mod_manager=True),
                         "https://www.nexusmods.com/dragonsdogma2/mods/1079?tab=files&file_id=13918&nmm=1")
        self.assertEqual(nexus.files_url("dragonsdogma2", 1079, 13918),
                         "https://www.nexusmods.com/dragonsdogma2/mods/1079?tab=files&file_id=13918")
        with self.assertRaises(nxm.NxmError):          # never forward to ourselves (loop)
            nxm.forward('"pythonw.exe" "C:\\x\\nxm_handler.pyw" "%1"', url)

    def test_nxm_register_roundtrip(self):
        import winreg
        from mm import nxm
        root = r"Software\CrankyModManagerTest\Classes"
        try:
            with winreg.CreateKey(winreg.HKEY_CURRENT_USER, root + r"\nxm\shell\open\command") as k:
                winreg.SetValueEx(k, "", 0, winreg.REG_SZ, '"D:\\Vortex\\Vortex.exe" -d "%1"')
            handler = self.tmp / "nxm_handler.pyw"
            nxm.register(handler, self.data, root=root)
            self.assertTrue(nxm.is_ours(nxm.read_command(root)))
            self.assertIn(str(handler), nxm.read_command(root))
            self.assertEqual(nxm.previous(self.data), '"D:\\Vortex\\Vortex.exe" -d "%1"')
            nxm.register(handler, self.data, root=root)            # again: must not save itself as "previous"
            self.assertEqual(nxm.previous(self.data), '"D:\\Vortex\\Vortex.exe" -d "%1"')
            self.assertEqual(nxm.unregister(self.data, root=root), '"D:\\Vortex\\Vortex.exe" -d "%1"')
            self.assertEqual(nxm.read_command(root), '"D:\\Vortex\\Vortex.exe" -d "%1"')
        finally:
            for sub in (r"\nxm\shell\open\command", r"\nxm\shell\open", r"\nxm\shell", r"\nxm", ""):
                try:
                    winreg.DeleteKey(winreg.HKEY_CURRENT_USER, root + sub)
                except OSError:
                    pass
            for sub in (r"Software\CrankyModManagerTest",):
                try:
                    winreg.DeleteKey(winreg.HKEY_CURRENT_USER, sub)
                except OSError:
                    pass

    def test_whats_new(self):
        from mm import github, nexus
        cl = {"2.14": ["old"], "2.15": ["- Added thing", "Fixed &amp; tidied"], "2.15.1": ["Fixed pawn"],
              "2.16": ["future"]}
        got = nexus.whats_new(cl, "2.14", "2.15.1")
        self.assertEqual(got, [["2.15.1", ["Fixed pawn"]], ["2.15", ["Added thing", "Fixed & tidied"]]])
        # Installed from an old page (version not logged): everything up to latest that's newer.
        self.assertEqual([v for v, _ in nexus.whats_new({"3.0.1": ["x"]}, "2.0", "3.0.2")], ["3.0.1"])
        self.assertTrue(nexus.version_key("6.2.10") > nexus.version_key("6.2.9"))
        self.assertEqual(nexus.version_key("v1.2.08"), nexus.version_key("1.2.8"))
        self.assertEqual(github.tag_commit("nightly-01451-22c713cef9372b918c08d3c0550fcec0ea6714e4"),
                         "22c713cef9372b918c08d3c0550fcec0ea6714e4")
        self.assertEqual(github.code_repo({"repo": "praydog/REFramework-nightly"}), "praydog/REFramework")

    def test_merge_cache_keeps_others(self):
        from mm import nexus
        nexus.save_cache(self.data, {"a": {"status": "update", "latest": "2"}, "b": {"status": "ok"}}, 100)
        checked = nexus.load_cache(self.data)["checked"]
        nexus.merge_cache(self.data, {"a": {"status": "ok", "latest": "2"}}, 99)
        c = nexus.load_cache(self.data)
        self.assertEqual(c["results"]["a"]["status"], "ok")
        self.assertEqual(c["results"]["b"]["status"], "ok")
        self.assertEqual((c["checked"], c["remaining"]), (checked, 99))

    def test_apply_reports_progress(self):
        mgr = self.adopt()
        b = make_zip(self.tmp / "dl" / "ModB.zip", {f"reframework/autorun/b{i}.lua": "x" for i in range(5)})
        seen = []
        mgr.apply(mgr.plan_install(b), log=lambda *_: None, progress=lambda d, t: seen.append((d, t)))
        self.assertEqual(seen[0], (0, 5))
        self.assertEqual(seen[-1], (5, 5))
        self.assertEqual([d for d, _ in seen], sorted(d for d, _ in seen))

    def test_nxm_queue(self):
        from mm import nxm
        self.assertEqual(nxm.dequeue(self.data), [])
        nxm.enqueue(self.data, "nxm://dragonsdogma2/mods/1/files/2?key=a&expires=1")
        nxm.enqueue(self.data, "nxm://dragonsdogma2/mods/3/files/4?key=b&expires=2")
        self.assertEqual(nxm.dequeue(self.data), ["nxm://dragonsdogma2/mods/1/files/2?key=a&expires=1",
                                                  "nxm://dragonsdogma2/mods/3/files/4?key=b&expires=2"])
        self.assertEqual(nxm.dequeue(self.data), [])                 # handed out once
        self.assertEqual(list(nxm.queue_dir(self.data).iterdir()), [])

    def test_settings_save(self):
        newdl = self.tmp / "MyDownloads"
        newdl.mkdir()
        config.save({"downloads_dir": newdl, "check_on_launch": False})
        cfg = config.load()
        self.assertEqual(cfg["downloads_dir"], newdl)
        self.assertFalse(cfg["check_on_launch"])
        self.assertEqual(cfg["game_dir"], self.game)                 # other entries kept
        with self.assertRaises(ValueError):
            config.save({"game_dir": self.tmp})                       # fixed: not editable

    def test_api_key_roundtrip(self):
        from mm import nexus
        old_file, old_env = nexus.KEY_FILE, os.environ.pop("NEXUS_API_KEY", None)
        nexus.KEY_FILE = self.tmp / "NexusCheck" / "apikey.dat"
        try:
            self.assertFalse(nexus.has_key())
            nexus.save_key("  abcDEF123456789xyz==\r\n")
            self.assertTrue(nexus.has_key())
            self.assertNotIn("abcDEF", nexus.KEY_FILE.read_text())      # stored encrypted
            self.assertEqual(nexus.api_key(), "abcDEF123456789xyz==")    # pasted whitespace dropped
            nexus.remove_key()
            self.assertFalse(nexus.has_key())
        finally:
            nexus.KEY_FILE = old_file
            if old_env:
                os.environ["NEXUS_API_KEY"] = old_env

    def test_self_update_check_and_download(self):
        from mm import __version__, github, selfupdate
        newer = "99.0.0"
        z = make_zip(self.tmp / "srv" / f"CrankyModManager-{newer}.zip", {
            "Cranky ModManager/Cranky ModManager.exe": "MZ new",
            "Cranky ModManager/_internal/base_library.zip": "lib",
            "Cranky ModManager/README.md": "readme"})
        rels = [
            {"tag_name": f"v{newer}", "published_at": "2026-12-01T00:00:00Z", "html_url": "u",
             "body": "- Cranky updates itself", "assets": [{"name": z.name, "browser_download_url": z.as_uri(),
                                                            "size": z.stat().st_size}]},
            {"tag_name": f"v{__version__}", "published_at": "2026-11-30T00:00:00Z", "html_url": "u", "body": "- old",
             "assets": [{"name": f"CrankyModManager-{__version__}.zip", "browser_download_url": "x", "size": 1}]},
        ]
        old = github.releases
        github.releases = lambda repo, count=40: rels
        try:
            rel = selfupdate.check()
            self.assertEqual(rel["number"], newer)
            self.assertEqual(rel["whats_new"], [[newer, ["Cranky updates itself"]]])
            github.releases = lambda repo, count=40: rels[1:]
            self.assertIsNone(selfupdate.check())                 # same version: nothing to do
        finally:
            github.releases = old
        app = selfupdate.download(rel, self.data)
        self.assertTrue((app / "Cranky ModManager.exe").is_file())
        self.assertTrue((app / "_internal" / "base_library.zip").is_file())
        self.assertFalse((self.data / "downloads" / f"CrankyModManager-{newer}.zip").exists())   # zip removed
        bad = make_zip(self.tmp / "srv2" / "CrankyModManager-99.0.1.zip", {"other/thing.txt": "x"})
        with self.assertRaises(github.GitHubError):
            selfupdate.download({"number": "99.0.1", "url": bad.as_uri(), "size": bad.stat().st_size}, self.data)

    def test_self_update_swap(self):
        import subprocess
        from mm import selfupdate

        def fake_app(root, tag):
            (root / "_internal").mkdir(parents=True)
            (root / "_internal" / f"{tag}.txt").write_text(tag)
            (root / "Cranky ModManager.exe").write_text(f"{tag} exe")
            (root / "README.md").write_text(f"{tag} readme")
            return root

        dest = fake_app(self.tmp / "app", "old")
        (dest / "data").mkdir()
        (dest / "data" / "state.json").write_text("mine")
        (dest / "config.json").write_text("{}")
        src = fake_app(self.tmp / "app" / "data" / "update" / "9.9" / "Cranky ModManager", "new")
        p = subprocess.Popen(["ping", "-n", "2", "127.0.0.1"], stdout=subprocess.DEVNULL)
        self.assertTrue(selfupdate.finish(src, dest, p.pid, relaunch=False))
        self.assertIsNotNone(p.poll())                                     # waited for it
        self.assertEqual((dest / "Cranky ModManager.exe").read_text(), "new exe")
        self.assertEqual(sorted(f.name for f in (dest / "_internal").iterdir()), ["new.txt"])
        self.assertEqual((dest / "README.md").read_text(), "new readme")
        self.assertEqual((dest / "data" / "state.json").read_text(), "mine")   # data untouched
        self.assertIn("Updated", (dest / "data" / "update" / "update.log").read_text())

        # A broken download: nothing to copy. The old version must come back intact.
        broken = self.tmp / "broken"
        broken.mkdir()
        self.assertFalse(selfupdate.finish(broken, dest, 999999, relaunch=False))
        self.assertEqual((dest / "Cranky ModManager.exe").read_text(), "new exe")
        self.assertTrue((dest / "_internal" / "new.txt").exists())

    def test_display_name_drops_stale_versions(self):
        dn = lambda name, ver: state.display_name({"name": name, "version": ver})  # noqa: E731
        self.assertEqual(dn("Hoarder Deluxe - ItemShade 2.0.2", "2.0.3"), "Hoarder Deluxe - ItemShade")
        self.assertEqual(dn("DD2 Map - Markers Only 0.6.9-markers", "0.6.9-markers"), "DD2 Map - Markers Only")
        self.assertEqual(dn("WilsDamageNumbers_v1.1.2", "9"), "WilsDamageNumbers")
        self.assertEqual(dn("PartyBox 0.10.7", "0.10.7"), "PartyBox")
        for keep in ("REFramework-D2D", "Unofficial Dragon's Dogma 2 Patch", "DD2WorldHUD", "_ScriptCore"):
            self.assertEqual(dn(keep, "1.0"), keep)

    def test_old_dev_kind_migrates(self):
        st = state.empty()
        st["mods"]["x"] = {"name": "X", "kind": "dev"}
        state.save(st, self.cfg["state_file"])
        m = state.load(self.cfg["state_file"])["mods"]["x"]
        self.assertEqual((m["kind"], m["own"]), ("local", True))

    # ---------- a new PC ----------

    def test_detect_game_and_fluffy(self):
        from mm import detect
        steam = self.tmp / "Steam"
        lib2 = self.tmp / "Library2"
        (steam / "steamapps").mkdir(parents=True)
        (steam / "steamapps" / "libraryfolders.vdf").write_text(
            '"libraryfolders"\n{\n "0"\n {\n  "path"  "%s"\n }\n "1"\n {\n  "path"  "%s"\n }\n}\n'
            % (str(steam).replace("\\", "\\\\"), str(lib2).replace("\\", "\\\\")))
        game = lib2 / "steamapps" / "common" / "Dragons Dogma 2"
        game.mkdir(parents=True)
        (game / "DD2.exe").write_bytes(b"MZ")
        (lib2 / "steamapps" / "appmanifest_2054970.acf").write_text('"AppState"\n{\n "installdir" "Dragons Dogma 2"\n}\n')
        self.assertEqual(detect.find_game([steam]), game)
        self.assertIsNone(detect.find_game([self.tmp / "nowhere"]))
        # Fluffy: its own folder or its Games\DragonsDogma2 folder both work.
        self.assertEqual(detect.fluffy_game_dir(self.game), self.fluffy)
        self.assertEqual(detect.fluffy_game_dir(self.fluffy), self.fluffy)
        self.assertIsNone(detect.fluffy_game_dir(self.tmp))
        (self.game / "DD2.exe").write_bytes(b"MZ")
        self.assertEqual(detect.find_fluffy(self.game), self.fluffy)   # Fluffy inside the game folder

    def test_fresh_config_has_no_paths(self):
        cfg_file = self.tmp / "fresh.json"
        cfg = config.load(cfg_file)                    # no file: a new PC
        self.assertIsNone(cfg["game_dir"])
        self.assertIsNone(cfg["dev_dir"])
        self.assertIsNone(cfg["fluffy_installed_ini"])
        config.save({"game_dir": self.game, "fluffy_game_dir": None}, cfg_file, setup=True)
        cfg = config.load(cfg_file)
        self.assertEqual(cfg["game_dir"], self.game)
        self.assertIsNone(cfg["fluffy_game_dir"])
        config.save({"dev_dir": self.dev}, cfg_file)
        config.save({"dev_dir": None}, cfg_file)       # cleared in Settings
        self.assertIsNone(config.load(cfg_file)["dev_dir"])

    def test_no_dev_folder(self):
        cfg = dict(self.cfg, dev_dir=None)
        self.assertEqual(devmods.projects(cfg, state.empty()), [])
        self.assertEqual(adopt.find_dev_mods(None), [])
        mgr = ops.Manager(cfg)
        mgr.st = state.empty()
        z = make_zip(self.tmp / "dl" / "Thing.zip", {"reframework/autorun/thing.lua": "x"})
        mgr.plan_install(z)                            # no dev folder to compare names with

    def test_setup_adopts_with_backup(self):
        self.assertFalse(config.is_set_up(self.cfg))
        msgs = []
        st, backup, skipped = adopt.execute(self.cfg, progress=msgs.append)
        self.assertTrue(backup.exists())
        self.assertIn("pak_mods/x0001-ModA.pak", zipfile.ZipFile(backup).namelist())
        self.assertEqual(list(st["mods"]), ["mod-a"])
        self.assertTrue((self.cfg["library_dir"] / self.a_zip.name).exists())
        self.assertTrue(config.is_set_up(self.cfg))
        self.assertTrue(any("Copying" in m for m in msgs))
        self.assertEqual(ops.Manager(self.cfg).verify(), [])
        with self.assertRaises(RuntimeError):
            adopt.execute(self.cfg)                    # never twice

    def test_setup_start_fresh(self):
        adopt.start_fresh(self.cfg)
        mgr = ops.Manager(self.cfg)
        self.assertEqual(mgr.st["mods"], {})
        self.assertEqual(self.read("reframework/autorun/ModA.lua"), "-- A v1")   # left alone

    def test_exe_link_command(self):
        from mm import handler, nxm
        self.assertTrue(handler.is_link("NXM://dragonsdogma2/mods/1/files/2"))
        self.assertFalse(handler.is_link(r"C:\some\file.zip"))
        src_cmd = nxm.our_command()
        self.assertIn("nxm_handler.pyw", src_cmd)
        old_frozen, old_exe = config.FROZEN, sys.executable
        try:
            config.FROZEN, sys.executable = True, r"C:\Games\Cranky ModManager\Cranky ModManager.exe"
            cmd = nxm.our_command()
            self.assertEqual(cmd, r'"C:\Games\Cranky ModManager\Cranky ModManager.exe" "%1"')
            self.assertTrue(nxm.is_ours(cmd))
            self.assertTrue(nxm.is_ours(src_cmd))
            self.assertFalse(nxm.is_ours(r'"D:\Vortex\Vortex.exe" -d "%1"'))
        finally:
            config.FROZEN, sys.executable = old_frozen, old_exe

    # ---------- mods released on GitHub ----------

    def test_known_github_mods(self):
        from mm import known
        qm = known.find("Hoarder Deluxe - Quartermaster")
        self.assertEqual(qm["repo"], "Back-to-the-Flux/Quartermaster")
        self.assertEqual(known.find("", "ItemShade-v2.0.2")["repo"], "Back-to-the-Flux/ItemShade")
        self.assertEqual(known.find("Hoarder Deluxe - GatherMarker 1.0.0")["repo"], "Back-to-the-Flux/GatherMarker")
        self.assertEqual(known.find("StorageStacker", "StorageStacker-2.4.2")["repo"], "Back-to-the-Flux/Quartermaster")
        self.assertIsNone(known.find("Bestiary", "Bestiary-123-2-8-18-1790000000"))
        self.assertEqual(known.find("Other", "Other-1.0", {"github": "https://github.com/someone/Other"}),
                         {"type": "github", "repo": "someone/Other", "asset": "*.zip"})
        self.assertEqual(known.parse_repo("https://github.com/a-b/c.d/releases/tag/v1"), "a-b/c.d")
        self.assertEqual(known.parse_repo("owner/name.git"), "owner/name")
        self.assertIsNone(known.parse_repo("not a repo"))

    def test_github_versions_and_notes(self):
        from mm import github
        rels = [
            {"tag_name": "v2.17.0", "published_at": "2026-12-01T03:52:26Z", "html_url": "u", "body":
             "## What's new\n- **Panel** remembers its place\n- Fix: F6 in Withdraw\n",
             "assets": [{"name": "Quartermaster-v2.17.0.zip", "browser_download_url": "x", "size": 5}]},
            {"tag_name": "v2.16.1", "published_at": "2026-11-20T00:00:00Z", "html_url": "u", "body": "- older fix",
             "assets": [{"name": "Quartermaster-v2.16.1.zip", "browser_download_url": "y", "size": 5}]},
            {"tag_name": "v2.16.0", "published_at": "2026-11-10T00:00:00Z", "html_url": "u", "body": "- older",
             "assets": [{"name": "Quartermaster-v2.16.0.zip", "browser_download_url": "z", "size": 5}]},
        ]
        mod = {"name": "Quartermaster", "version": "2.16.0",
               "source": {"type": "github", "repo": "Back-to-the-Flux/Quartermaster", "asset": "Quartermaster-*.zip"}}
        rel = github.latest_release("Back-to-the-Flux/Quartermaster", "Quartermaster-*.zip", rels)
        self.assertEqual((rel["number"], rel["asset_name"]), ("2.17.0", "Quartermaster-v2.17.0.zip"))
        self.assertEqual(github.evaluate(mod, rel)["status"], "update")
        self.assertEqual(github.evaluate(dict(mod, version="2.17.0"), rel)["status"], "ok")
        self.assertEqual(github.evaluate(dict(mod, version="2.17.1"), rel)["status"], "ok")    # dev build ahead
        notes = github._whats_new(mod, rel, rels)
        self.assertEqual([v for v, _ in notes], ["2.17.0", "2.16.1"])
        self.assertEqual(notes[0][1], ["What's new", "Panel remembers its place", "Fix: F6 in Withdraw"])
        self.assertEqual(github.download_name(mod, "2.17.0"), "Quartermaster-2.17.0.zip")
        ref = {"source": {"type": "github", "repo": "praydog/REFramework-nightly", "asset": "REFramework.zip"}}
        self.assertEqual(github.download_name(ref, "01451"), "REFramework-nightly-01451.zip")

    def test_github_download_keeps_whole_zip(self):
        from mm import github
        z = make_zip(self.tmp / "srv" / "Quartermaster-v2.17.0.zip",
                     {"modinfo.ini": "name=Q\nversion=2.17.0\n", "reframework/autorun/q.lua": "--"})
        rel = {"number": "2.17.0", "url": z.as_uri(), "size": z.stat().st_size}
        mod = {"source": {"type": "github", "repo": "Back-to-the-Flux/Quartermaster", "asset": "Quartermaster-*.zip"}}
        out = github.download(rel, mod, self.tmp / "dl")
        self.assertEqual(out.name, "Quartermaster-2.17.0.zip")
        self.assertIn("reframework/autorun/q.lua", zipfile.ZipFile(out).namelist())   # not cut to dinput8.dll

    def test_github_mod_adopted_and_updated(self):
        # Fluffy installed a release zip of Quartermaster downloaded from GitHub.
        q = make_zip(self.fluffy / "Mods" / "Quartermaster-v2.16.1.zip", {
            "Quartermaster/modinfo.ini": "name=Hoarder Deluxe - Quartermaster\nversion=2.16.1\n",
            "Quartermaster/reframework/autorun/Quartermaster.lua": "-- 2.16.1"})
        (self.game / "reframework/autorun/Quartermaster.lua").write_text("-- 2.16.1")
        with open(self.fluffy / "installed.ini", "ab") as f:
            f.write(b"[Quartermaster]\r\nModName=Hoarder Deluxe - Quartermaster\r\ninstalltype=normal\r\n"
                    b"file=reframework/autorun/Quartermaster.lua\r\n")
        st, _, _ = adopt.execute(self.cfg)
        m = next(m for m in st["mods"].values() if m["name"] == "Hoarder Deluxe - Quartermaster")
        self.assertEqual(m["kind"], "github")
        self.assertEqual(m["source"]["repo"], "Back-to-the-Flux/Quartermaster")
        self.assertEqual(m["version"], "2.16.1")
        self.assertTrue(q.exists())

        # The update downloaded from GitHub replaces it and stays a GitHub mod.
        mgr = ops.Manager(self.cfg)
        mid = state.find_mod(mgr.st, "Hoarder Deluxe - Quartermaster")
        new = make_zip(self.tmp / "dl" / "Quartermaster-2.17.0.zip", {
            "Quartermaster/modinfo.ini": "name=Hoarder Deluxe - Quartermaster\nversion=2.17.0\n",
            "Quartermaster/reframework/autorun/Quartermaster.lua": "-- 2.17.0"})
        mgr = self.run_plan(mgr, mgr.plan_install(new, replace=mid))
        m = mgr.st["mods"][mid]
        self.assertEqual((m["kind"], m["version"]), ("github", "2.17.0"))
        self.assertEqual(self.read("reframework/autorun/Quartermaster.lua"), "-- 2.17.0")

    def test_existing_state_gets_linked(self):
        mgr = self.adopt()
        st = mgr.st
        st["mods"]["itemshade"] = {"name": "Hoarder Deluxe - ItemShade", "kind": "local", "own": True,
                                   "nexus_id": 0, "version": "2.0.2", "archive": "ItemShade-2.0.2.zip",
                                   "option_root": "", "enabled": True, "added": "", "files": {}}
        st["order"].append("itemshade")
        state.save(st, self.cfg["state_file"])
        m = ops.Manager(self.cfg).st["mods"]["itemshade"]          # linked on load
        self.assertEqual((m["kind"], m["source"]["repo"], m["own"]), ("github", "Back-to-the-Flux/ItemShade", True))
        mgr = ops.Manager(self.cfg)
        mgr.set_nexus("itemshade", 999)                            # you can still point it at Nexus
        m = ops.Manager(self.cfg).st["mods"]["itemshade"]
        self.assertEqual((m["kind"], m.get("source")), ("nexus", None))


if __name__ == "__main__":
    unittest.main(verbosity=2)
