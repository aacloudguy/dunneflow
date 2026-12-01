"""The committed icons are the containers their names say, from the master that ships.

`packaging/icon/render_svg_icon.py` guards its own render, but only when somebody runs it, and
it needs `rsvg-convert`. These read the committed files with the standard library alone, on
every platform, so a container replaced by hand -- or by the retired `build_supplied_icon.py`,
which would put the old sky-blue mark back -- goes red in the suite rather than in a Dock.
"""

from __future__ import annotations

import re
import struct
from pathlib import Path

ICON = Path(__file__).resolve().parent.parent / "packaging" / "icon"
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


def _png_size(data: bytes) -> tuple[int, int]:
    assert data[:8] == PNG_SIGNATURE and data[12:16] == b"IHDR", "not a PNG"
    w, h = struct.unpack(">II", data[16:24])
    return w, h


def test_every_hicolor_png_is_the_size_its_directory_says() -> None:
    pngs = sorted((ICON / "hicolor").rglob("*.png"))
    sizes = []
    for png in pngs:
        m = re.fullmatch(r"(\d+)x\1", png.parent.parent.name)
        assert m is not None, png
        px = int(m.group(1))
        assert _png_size(png.read_bytes()) == (px, px), png
        sizes.append(px)
    assert sorted(sizes) == [16, 22, 24, 32, 48, 64, 96, 128, 256, 512]


def test_the_ico_holds_the_windows_ladder_as_pngs() -> None:
    data = (ICON / "dunneflow.ico").read_bytes()
    reserved, kind, count = struct.unpack("<HHH", data[:6])
    assert (reserved, kind) == (0, 1)
    widths = []
    for i in range(count):
        w, h, *_rest, size, offset = struct.unpack("<BBBBHHII", data[6 + 16 * i: 22 + 16 * i])
        px = w or 256
        assert (w, h) == (px % 256, px % 256)
        assert _png_size(data[offset: offset + size]) == (px, px)
        widths.append(px)
    assert widths == [16, 20, 24, 32, 40, 48, 64, 128, 256]


def test_the_icns_holds_a_1024_image() -> None:
    """`ic10` is the 512@2x slot; read from the container, not the ladder that went in."""
    data = (ICON / "dunneflow.icns").read_bytes()
    assert data[:4] == b"icns" and struct.unpack(">I", data[4:8])[0] == len(data)
    found: dict[bytes, bytes] = {}
    at = 8
    while at < len(data):
        kind, length = data[at: at + 4], struct.unpack(">I", data[at + 4: at + 8])[0]
        found[kind] = data[at + 8: at + length]
        at += length
    assert b"ic10" in found, sorted(found)
    assert _png_size(found[b"ic10"]) == (1024, 1024)


def test_the_master_sits_on_the_house_navy_tile() -> None:
    """DunneCorp `ui.md` §1: 824 at a 100 margin, rx 185, the navy gradient, the steel rim,
    and an outer outline lighter than the navy -- on the cream-and-brown rabbit the owner chose,
    not the pink one the standards evidence was first copied from."""
    svg = (ICON / "dunneflow-rabbit.svg").read_text(encoding="utf-8")
    assert 'viewBox="0 0 1024 1024"' in svg
    assert '<rect x="100" y="100" width="824" height="824" rx="185"/>' in svg
    assert 'stop-color="#12233D"' in svg and 'stop-color="#060E1C"' in svg
    assert re.search(r'stroke="#2B6BB8" stroke-opacity="0\.35"', svg)
    assert 'fill="#2B4F86"' in svg
    assert 'fill="url(#fur)"' in svg and 'fill="#7A5A3C"' in svg
    for pink in ("#FAB1A9", "#E79A94", "#FB4676"):
        assert pink not in svg, f"{pink} is the pink scheme's"
