"""Draw Cranky ModManager's icon: a gear turned by a crank handle, in the app's dark-theme
colours. Writes assets/cranky.ico (16-256 px) and assets/cranky.png (preview).

    python tools/make_icon.py
"""
import math
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
S = 1024                                   # drawn big, scaled down for each size

BG = (43, 45, 49, 255)                     # PANEL
EDGE = (58, 60, 66, 255)                   # BORDER
GEAR = (108, 182, 255, 255)                # BLUE
HOLE = (30, 31, 34, 255)                   # BG
CRANK = (232, 168, 90, 255)                # ORANGE
KNOB = (255, 214, 150, 255)


def gear_polygon(cx, cy, r_out, r_in, teeth, rot=0.0):
    pts = []
    step = 2 * math.pi / teeth
    for i in range(teeth):
        a = rot + i * step
        # tooth: flat top between 18%..42% of the step, root elsewhere
        for frac, r in ((0.00, r_in), (0.16, r_in), (0.26, r_out), (0.50, r_out), (0.60, r_in)):
            t = a + frac * step
            pts.append((cx + r * math.cos(t), cy + r * math.sin(t)))
    return pts


def draw():
    im = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    pad = 40
    d.rounded_rectangle((pad, pad, S - pad, S - pad), radius=200, fill=BG, outline=EDGE, width=24)

    cx, cy = S * 0.46, S * 0.54
    d.polygon(gear_polygon(cx, cy, 330, 262, 10, rot=0.12), fill=GEAR)
    d.ellipse((cx - 120, cy - 120, cx + 120, cy + 120), fill=HOLE)

    # crank: arm from the gear's hub up and to the right, handle knob at the end
    hx, hy = S * 0.78, S * 0.22
    d.line((cx, cy, hx, hy), fill=CRANK, width=96)
    d.ellipse((cx - 80, cy - 80, cx + 80, cy + 80), fill=CRANK)
    d.ellipse((hx - 105, hy - 105, hx + 105, hy + 105), fill=KNOB, outline=CRANK, width=36)
    return im


def main():
    out = ROOT / "assets"
    out.mkdir(exist_ok=True)
    big = draw()
    big.resize((256, 256), Image.LANCZOS).save(out / "cranky.png")
    sizes = [(n, n) for n in (16, 24, 32, 48, 64, 128, 256)]
    big.resize((256, 256), Image.LANCZOS).save(out / "cranky.ico", sizes=sizes)
    print(out / "cranky.ico")


if __name__ == "__main__":
    main()
