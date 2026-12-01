"""From source, Windows starts this for Nexus "Mod Manager Download" links (nxm://...).
The exe handles them itself ("Cranky ModManager.exe" "nxm://..."). See mm/handler.py."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from mm import handler  # noqa: E402

if __name__ == "__main__" and len(sys.argv) > 1:
    handler.main(sys.argv[1])
