"""Build the distributable zip: muse-gadget-windows-v0.1.0.zip
Layout inside: double-click installer at the top, src/, tools/, docs.
Zip entries carry proper file-type bits (0o100644 / 0o100755 for .bat is
not needed on Windows, but keep modes sane for other extractors).
Run: python3 tools/build_package.py
"""
import os, sys, zipfile
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
VERSION = "0.1.0"
OUT = ROOT / f"muse-gadget-windows-v{VERSION}.zip"
INCLUDE_DIRS = ["src", "tools"]
INCLUDE_FILES = ["README.md", "SPEC.md", "BUILD-LOG.md",
                 "Install Muse Gadget.bat", "Muse Gadget for Windows.bat"]
SKIP = {"__pycache__", ".pyc"}
def main():
    if OUT.exists(): OUT.unlink()
    count = 0
    with zipfile.ZipFile(OUT, "w", zipfile.ZIP_DEFLATED) as z:
        for name in INCLUDE_FILES:
            p = ROOT / name
            if p.exists():
                zi = zipfile.ZipInfo(f"muse-gadget-windows/{name}")
                zi.external_attr = 0o100644 << 16
                z.writestr(zi, p.read_bytes()); count += 1
        for d in INCLUDE_DIRS:
            for p in sorted((ROOT / d).rglob("*")):
                if p.is_dir() or any(s in p.name for s in SKIP) or "__pycache__" in p.parts: continue
                arc = f"muse-gadget-windows/{p.relative_to(ROOT).as_posix()}"
                zi = zipfile.ZipInfo(arc); zi.external_attr = 0o100644 << 16
                z.writestr(zi, p.read_bytes()); count += 1
    print(f"wrote {OUT} ({OUT.stat().st_size} bytes, {count} files)")
if __name__ == "__main__": main()
