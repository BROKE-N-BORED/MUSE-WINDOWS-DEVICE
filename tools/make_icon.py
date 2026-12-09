"""Generate the app icon (packaging/muse-gadget.ico) — run in CI on the
Windows builder, or locally:  python3 tools/make_icon.py [output.ico]

Design: dark rounded square with a gold spiral (the Muse Gadget mark for
this project). Drawn with Pillow at 256px and saved as a multi-size .ico
(256/128/64/48/32/24/16) so the installer, the exe, and the shortcuts all
show it crisply. No binary asset is committed to the repo — this script is
the source of the icon.
"""
import math, sys
from pathlib import Path

def main():
    from PIL import Image, ImageDraw
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parents[1] / "packaging" / "muse-gadget.ico"
    out.parent.mkdir(parents=True, exist_ok=True)
    S = 256
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([8, 8, S - 8, S - 8], radius=52, fill=(26, 28, 40, 255))
    cx = cy = S / 2
    pts = []
    turns = 2.6
    for i in range(400):
        theta = (i / 399) * turns * 2 * math.pi
        r = 6 + (92 - 6) * (theta / (turns * 2 * math.pi))
        pts.append((cx + r * math.cos(theta), cy + r * math.sin(theta)))
    d.line(pts, fill=(232, 183, 76, 255), width=15, joint="curve")
    d.ellipse([cx - 11, cy - 11, cx + 11, cy + 11], fill=(232, 183, 76, 255))
    sizes = [(s, s) for s in (256, 128, 64, 48, 32, 24, 16)]
    img.save(out, format="ICO", sizes=sizes)
    print(f"wrote {out} ({out.stat().st_size} bytes)")

if __name__ == "__main__":
    main()
