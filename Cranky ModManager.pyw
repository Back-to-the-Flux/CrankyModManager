"""Double-click to open Cranky ModManager (no console). This is also the exe's entry point:
  * with an nxm:// link as its argument it hands the link over instead (mm/handler.py);
  * with --finish-update <folder> <pid> it's a freshly downloaded version installing itself
    over the old copy (mm/selfupdate.py).
"""
import sys
from pathlib import Path

if not getattr(sys, "frozen", False):
    sys.path.insert(0, str(Path(__file__).resolve().parent))

if "--finish-update" in sys.argv:
    from mm import selfupdate
    selfupdate.finish_from_args(sys.argv)
    sys.exit(0)

from mm import gui, handler  # noqa: E402

if len(sys.argv) > 1 and handler.is_link(sys.argv[1]):
    handler.main(sys.argv[1])
else:
    gui.main()
