"""Render every shipped DunneFlow icon from the one SVG master beside it.

**This is what ships, from 2026-12-01.** `dunneflow-rabbit.svg` is Tom's rabbit drawing traced
to curves, in cream and brown (fawn #A27E58 on the back to cream #F1E3C6), on the house navy
tile (DunneCorp `ui.md` §1): 824 px at a 100 px margin on the 1024 canvas, corner radius 185,
the navy gradient #12233D to #060E1C, and a steel rim of #2B6BB8 at 35%. Its outer outline is
#2B4F86 rather than near-black, because an outline that meets the navy must be lighter than the
navy or it vanishes into it. **Edit the SVG and run this; never edit a PNG, the `.icns` or the
`.ico`.**

`build_supplied_icon.py` and `rabbit-head.png` are kept as the record of the path before this
one -- the raster rabbit on sky blue -- and no longer make anything that ships.

Run it (macOS, or anywhere with `rsvg-convert`; `brew install librsvg`):

    python3 packaging/icon/render_svg_icon.py           # render and install
    python3 packaging/icon/render_svg_icon.py --check   # render, compare, write nothing

**One renderer, every size rendered from the vector.** `rsvg-convert` draws each PNG at its own
size from the SVG rather than shrinking a 1024 raster, so nothing here depends on Pillow and
no size inherits another's resampling. Three containers come out of those PNGs:

- `dunneflow.icns` -- the macOS `.iconset` ladder (16, 32, 128, 256, 512, each @1x and @2x),
  packed by `iconutil`, which is macOS's alone. Off a Mac the committed `.icns` is left
  untouched and the script says so (design rule 1: no filter is ever silent).
- `dunneflow.ico` -- 16, 20, 24, 32, 40, 48, 64, 128 and 256, every entry a PNG. Written here
  with the standard library: the ICO directory is sixteen bytes an entry, and a PNG entry has
  been valid since Windows Vista.
- `hicolor/<N>x<N>/apps/dunneflow.png` -- 16, 22, 24, 32, 48, 64, 96, 128, 256 and 512, laid
  out exactly as installed so `release-linux.sh` copies it with no opinion of its own.

**Three guards, and each one is a reason the build could look right and not be.**

1. Every PNG's pixel size is the size its name says (`icon_32x32@2x.png` is 64 px, or the
   `.icns` builds and looks soft), and so is every `.ico` directory entry.
2. The `.icns`, unpacked again with `iconutil -c iconset`, yields a 1024 px
   `icon_512x512@2x.png` -- the container is checked, not the ladder that went into it.
3. Every installed file is byte-identical to this run's render, so a stale file left in place
   by a failed copy cannot pass.

**Byte-identical holds against the `rsvg-convert` this was rendered with**, and is printed for
that reason: the old `.ico` came out 1,665 bytes different under another Pillow, and a newer
librsvg can do the same. A `--check` that fails on a machine the files were not made on, with
the mark unchanged, is churn -- revert it rather than commit it (DunneCorp `icons.md` §6).
"""

from __future__ import annotations

import argparse
import re
import shutil
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
MASTER = HERE / "dunneflow-rabbit.svg"
NAME = "dunneflow"

# The `.iconset` names are a contract with `iconutil`: the name says the point size and the
# scale, and the file has to hold that many pixels.
ICONSET = [
    ("icon_16x16.png", 16), ("icon_16x16@2x.png", 32),
    ("icon_32x32.png", 32), ("icon_32x32@2x.png", 64),
    ("icon_128x128.png", 128), ("icon_128x128@2x.png", 256),
    ("icon_256x256.png", 256), ("icon_256x256@2x.png", 512),
    ("icon_512x512.png", 512), ("icon_512x512@2x.png", 1024),
]
# 48 is Explorer's medium-icons view and is in neither other ladder.
ICO_LADDER = [16, 20, 24, 32, 40, 48, 64, 128, 256]
# The freedesktop hicolor sizes; 22 and 96 are Linux's alone.
HICOLOR_LADDER = [16, 22, 24, 32, 48, 64, 96, 128, 256, 512]

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


class GuardFailed(Exception):
    """A guard went red. The message says which, and about which file."""


def png_size(data: bytes) -> tuple[int, int]:
    """Width and height out of the IHDR chunk, which is always the first."""
    if data[:8] != PNG_SIGNATURE or data[12:16] != b"IHDR":
        raise GuardFailed("not a PNG")
    width, height = struct.unpack(">II", data[16:24])
    return width, height


def size_in_name(name: str) -> int:
    """The pixel size a file's own name promises: `icon_32x32@2x.png` is 64."""
    m = re.fullmatch(r"icon_(\d+)x(\d+)(@2x)?\.png", name)
    if m is None or m.group(1) != m.group(2):
        raise GuardFailed(f"{name}: not an iconset name")
    return int(m.group(1)) * (2 if m.group(3) else 1)


def size_in_hicolor_path(path: Path) -> int:
    """`hicolor/48x48/apps/dunneflow.png` is 48."""
    m = re.fullmatch(r"(\d+)x(\d+)", path.parent.parent.name)
    if m is None or m.group(1) != m.group(2) or path.parent.name != "apps":
        raise GuardFailed(f"{path}: not a hicolor path")
    return int(m.group(1))


def check_png(data: bytes, expected: int, label: str) -> None:
    """Guard 1, for one file."""
    got = png_size(data)
    if got != (expected, expected):
        raise GuardFailed(f"{label}: is {got[0]}x{got[1]}, its name says {expected}x{expected}")


def ico_entries(data: bytes) -> list[tuple[int, int, bytes]]:
    """Each entry of an `.ico` as (width, height, image bytes); 0 in the directory is 256."""
    reserved, kind, count = struct.unpack("<HHH", data[:6])
    if reserved != 0 or kind != 1:
        raise GuardFailed("not an ICO")
    out = []
    for i in range(count):
        w, h, _colours, _res, _planes, _bpp, size, offset = struct.unpack(
            "<BBBBHHII", data[6 + 16 * i: 22 + 16 * i])
        out.append((w or 256, h or 256, data[offset: offset + size]))
    return out


def write_ico(pngs: list[bytes]) -> bytes:
    """An `.ico` whose every entry is a PNG, smallest first."""
    header = struct.pack("<HHH", 0, 1, len(pngs))
    offset = 6 + 16 * len(pngs)
    directory, body = b"", b""
    for data in pngs:
        w, h = png_size(data)
        directory += struct.pack("<BBBBHHII", w % 256, h % 256, 0, 0, 1, 32, len(data), offset)
        body += data
        offset += len(data)
    return header + directory + body


def renderer_version() -> str:
    rsvg = shutil.which("rsvg-convert")
    if rsvg is None:
        raise SystemExit("rsvg-convert is not on PATH — `brew install librsvg` "
                         "(or the librsvg2-bin package on Linux)")
    out = subprocess.run([rsvg, "--version"], check=True, capture_output=True, text=True)
    return out.stdout.splitlines()[0].strip()


def render(px: int, into: Path) -> bytes:
    """One PNG at `px`, drawn from the vector at that size."""
    subprocess.run(["rsvg-convert", "-w", str(px), "-h", str(px), str(MASTER), "-o", str(into)],
                   check=True)
    data = into.read_bytes()
    check_png(data, px, into.name)
    return data


def build(stage: Path, mac: bool) -> dict[str, bytes]:
    """Render everything into `stage`, guarded, and return it keyed by its path under HERE."""
    cache: dict[int, bytes] = {}
    renders = stage / "renders"
    renders.mkdir()

    def at(px: int) -> bytes:
        if px not in cache:
            cache[px] = render(px, renders / f"{px}.png")
        return cache[px]

    files: dict[str, bytes] = {}

    for px in HICOLOR_LADDER:
        rel = f"hicolor/{px}x{px}/apps/{NAME}.png"
        files[rel] = at(px)
        check_png(files[rel], size_in_hicolor_path(Path(rel)), rel)

    ico = write_ico([at(px) for px in ICO_LADDER])
    entries = ico_entries(ico)
    if [w for w, _h, _d in entries] != ICO_LADDER:
        raise GuardFailed(f"{NAME}.ico holds {[w for w, _h, _d in entries]}, not {ICO_LADDER}")
    for w, h, data in entries:
        check_png(data, w, f"{NAME}.ico entry {w}x{h}")
    files[f"{NAME}.ico"] = ico

    if mac:
        iconset = stage / f"{NAME}.iconset"
        iconset.mkdir()
        for name, px in ICONSET:
            check_png(at(px), size_in_name(name), name)
            (iconset / name).write_bytes(at(px))
        icns = stage / f"{NAME}.icns"
        subprocess.run(["iconutil", "-c", "icns", str(iconset), "-o", str(icns)], check=True)
        # Guard 2: the container, unpacked, still holds the full-size image.
        unpacked = stage / "unpacked.iconset"
        subprocess.run(["iconutil", "-c", "iconset", str(icns), "-o", str(unpacked)], check=True)
        big = unpacked / "icon_512x512@2x.png"
        if not big.exists():
            raise GuardFailed(f"{NAME}.icns unpacks without icon_512x512@2x.png")
        check_png(big.read_bytes(), 1024, f"{NAME}.icns → icon_512x512@2x.png")
        files[f"{NAME}.icns"] = icns.read_bytes()
    return files


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Render every shipped DunneFlow icon from the one SVG master.")
    parser.add_argument("--check", action="store_true",
                        help="render and compare with the committed files; write nothing")
    args = parser.parse_args()

    version = renderer_version()
    mac = sys.platform == "darwin"
    print(f"master      {MASTER.name}  ({MASTER.stat().st_size:,} bytes)")
    print(f"renderer    {version}")

    with tempfile.TemporaryDirectory(prefix="dunneflow-icon-") as tmp:
        try:
            files = build(Path(tmp), mac)
        except GuardFailed as e:
            print(f"guard failed: {e}")
            return 1

        if args.check:
            stale = [rel for rel, data in sorted(files.items())
                     if not (HERE / rel).exists() or (HERE / rel).read_bytes() != data]
            for rel in stale:
                print(f"differs     {rel}")
            if stale:
                print(f"{len(stale)} of {len(files)} committed files are not this render "
                      f"(see the docstring on churn across renderer versions)")
                return 1
            print(f"all {len(files)} committed files are this render")
        else:
            for rel, data in sorted(files.items()):
                dest = HERE / rel
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(data)
            # Guard 3: what is installed is what was rendered, byte for byte.
            for rel, data in files.items():
                if (HERE / rel).read_bytes() != data:
                    print(f"guard failed: {rel} on disk is not this run's render")
                    return 1
            for rel, data in sorted(files.items()):
                print(f"wrote       {rel}  ({len(data):,} bytes)")

    if not mac:
        print(f"\n{NAME}.icns left untouched — `iconutil` is macOS's, and this is "
              f"{sys.platform}. Rebuild it on a Mac if the master changes.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
