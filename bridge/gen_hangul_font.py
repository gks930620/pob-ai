"""Build the Hangul glyph sheet that lets Path of Building draw Korean text.

PoB's own fonts are bitmap sheets holding only 128 ASCII glyphs, so Korean shows
up as "[U+AC00]". This renders every Hangul syllable from a font installed on
this PC into one PNG, plus a small Lua table describing it. hangul_text.lua then
draws Korean from that sheet.

Uses only Windows GDI and the standard library. The output is generated per PC
(bridge/generated/, not committed) because it is derived from a system font.
"""
from __future__ import annotations

import ctypes
import struct
import zlib
from ctypes import wintypes
from pathlib import Path

OUT_DIR = Path(__file__).resolve().parent / "generated"
FONTS = ["Malgun Gothic", "맑은 고딕", "Noto Sans KR", "Gulim", "굴림"]
CELL = 28          # pixels per glyph cell in the sheet
GLYPH_H = 26       # font line height drawn inside a cell (1px margin each side)
COLS = 107

# Everything beyond ASCII that PoB text or Korean translations are likely to use.
EXTRA = (
    "·…‘’“”※→←↑↓↔×÷°•–—±≤≥≠％～「」『』【】〈〉《》"
    "①②③④⑤⑥⑦⑧⑨⑩★☆○●◎◇◆□■△▲▽▼♥♡✓"
    "áàâäãåçéèêëíìîïñóòôöõúùûüýÀÁÂÄÇÉÈÊËÍÎÏÑÓÔÖÚÛÜ"
)


def codepoints() -> list[int]:
    cps = list(range(0xAC00, 0xD7A4))      # Hangul syllables
    cps += list(range(0x3131, 0x318F))     # Hangul compatibility jamo (ㅋㅋ, ㅠㅠ)
    cps += [ord(c) for c in dict.fromkeys(EXTRA)]
    return cps


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [("biSize", wintypes.DWORD), ("biWidth", wintypes.LONG), ("biHeight", wintypes.LONG),
                ("biPlanes", wintypes.WORD), ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD),
                ("biSizeImage", wintypes.DWORD), ("biXPelsPerMeter", wintypes.LONG),
                ("biYPelsPerMeter", wintypes.LONG), ("biClrUsed", wintypes.DWORD), ("biClrImportant", wintypes.DWORD)]


class SIZE(ctypes.Structure):
    _fields_ = [("cx", wintypes.LONG), ("cy", wintypes.LONG)]


def gdi32():
    """gdi32 with 64-bit safe signatures."""
    gdi = ctypes.windll.gdi32
    H, I = wintypes.HANDLE, ctypes.c_int
    gdi.CreateCompatibleDC.restype, gdi.CreateCompatibleDC.argtypes = H, [H]
    gdi.CreateDIBSection.restype = H
    gdi.CreateDIBSection.argtypes = [H, ctypes.c_void_p, wintypes.UINT, ctypes.POINTER(ctypes.c_void_p), H, wintypes.DWORD]
    gdi.CreateFontW.restype = H
    gdi.CreateFontW.argtypes = [I] * 5 + [wintypes.DWORD] * 8 + [wintypes.LPCWSTR]
    gdi.SelectObject.restype, gdi.SelectObject.argtypes = H, [H, H]
    gdi.SetTextColor.argtypes = [H, wintypes.DWORD]
    gdi.SetBkColor.argtypes = [H, wintypes.DWORD]
    gdi.SetBkMode.argtypes = [H, I]
    gdi.ExtTextOutW.argtypes = [H, I, I, wintypes.UINT, ctypes.POINTER(wintypes.RECT), wintypes.LPCWSTR, wintypes.UINT, ctypes.c_void_p]
    gdi.GetTextExtentPoint32W.argtypes = [H, wintypes.LPCWSTR, I, ctypes.POINTER(SIZE)]
    gdi.GetTextFaceW.argtypes = [H, I, wintypes.LPWSTR]
    gdi.DeleteObject.argtypes = [H]
    gdi.DeleteDC.argtypes = [H]
    return gdi


def render(face: str, cps: list[int]) -> tuple[bytes, int, int, list[int]]:
    gdi = gdi32()

    rows = -(-len(cps) // COLS)
    width, height = COLS * CELL, rows * CELL
    hdc = gdi.CreateCompatibleDC(None)
    bmi = BITMAPINFOHEADER(ctypes.sizeof(BITMAPINFOHEADER), width, -height, 1, 32, 0, 0, 0, 0, 0, 0)
    bits = ctypes.c_void_p()
    bmp = gdi.CreateDIBSection(hdc, ctypes.byref(bmi), 0, ctypes.byref(bits), None, 0)
    if not bmp:
        raise OSError("could not create the drawing surface")
    font = gdi.CreateFontW(GLYPH_H, 0, 0, 0, 400, 0, 0, 0, 1, 0, 0, 4, 0, face)  # DEFAULT_CHARSET, ANTIALIASED
    old_bmp, old_font = gdi.SelectObject(hdc, bmp), gdi.SelectObject(hdc, font)
    gdi.SetTextColor(hdc, 0x00FFFFFF)
    gdi.SetBkColor(hdc, 0)
    gdi.SetBkMode(hdc, 1)  # TRANSPARENT; the surface starts out black

    advances, size = [], SIZE()
    for i, cp in enumerate(cps):
        x, y = (i % COLS) * CELL, (i // COLS) * CELL
        ch = chr(cp)
        gdi.GetTextExtentPoint32W(hdc, ch, 1, ctypes.byref(size))
        advances.append(min(size.cx, CELL - 2))
        clip = wintypes.RECT(x + 1, y + 1, x + CELL - 1, y + CELL - 1)
        gdi.ExtTextOutW(hdc, x + 1, y + 1, 4, ctypes.byref(clip), ch, 1, None)  # ETO_CLIPPED
    gdi.GdiFlush()
    raw = ctypes.string_at(bits, width * height * 4)  # BGRA, top-down

    gdi.SelectObject(hdc, old_font)
    gdi.SelectObject(hdc, old_bmp)
    gdi.DeleteObject(font)
    gdi.DeleteObject(bmp)
    gdi.DeleteDC(hdc)
    return raw, width, height, advances


def write_png(path: Path, bgra: bytes, width: int, height: int) -> None:
    """White pixels whose alpha is the rendered brightness, so PoB can tint them."""
    alpha = bgra[1::4]  # green channel of white-on-black text
    rgba = bytearray(b"\xff") * (width * height * 4)
    rgba[3::4] = alpha
    stride = width * 4
    data = bytearray()
    for y in range(height):
        data.append(0)  # filter type: none
        data += rgba[y * stride:(y + 1) * stride]

    def chunk(kind: bytes, body: bytes) -> bytes:
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))

    png = b"\x89PNG\r\n\x1a\n"
    png += chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0))
    png += chunk(b"IDAT", zlib.compress(bytes(data), 6))
    png += chunk(b"IEND", b"")
    path.write_bytes(png)


def installed(face: str) -> bool:
    gdi = gdi32()
    hdc = gdi.CreateCompatibleDC(None)
    font = gdi.CreateFontW(GLYPH_H, 0, 0, 0, 400, 0, 0, 0, 1, 0, 0, 4, 0, face)
    old = gdi.SelectObject(hdc, font)
    name = ctypes.create_unicode_buffer(64)
    gdi.GetTextFaceW(hdc, 64, name)
    gdi.SelectObject(hdc, old)
    gdi.DeleteObject(font)
    gdi.DeleteDC(hdc)
    return name.value.lower() == face.lower()


def main() -> Path:
    face = next((f for f in FONTS if installed(f)), None)
    if not face:
        raise SystemExit("No Korean font found (looked for: " + ", ".join(FONTS) + ").")
    cps = codepoints()
    raw, width, height, adv = render(face, cps)
    OUT_DIR.mkdir(exist_ok=True)
    write_png(OUT_DIR / "hangul.png", raw, width, height)

    n_syll = 0xD7A4 - 0xAC00
    lines = [
        "-- Generated by gen_hangul_font.py; describes generated/hangul.png",
        "return {",
        f"\tface = {face!r},".replace("'", '"'),
        f"\tcell = {CELL}, glyphH = {GLYPH_H}, cols = {COLS}, width = {width}, height = {height},",
        f"\tsyllableAdvance = {max(adv[:n_syll])},",
        "\t-- [codepoint] = { cell index, advance in pixels at glyphH }",
        "\tother = {",
    ]
    for i in range(n_syll, len(cps)):
        lines.append(f"\t\t[{cps[i]}] = {{ {i}, {adv[i]} }},")
    lines += ["\t},", "}", ""]
    (OUT_DIR / "hangul.lua").write_text("\n".join(lines), encoding="utf-8")
    print(f"Korean glyph sheet ready: {face}, {len(cps)} glyphs, {width}x{height}")
    return OUT_DIR / "hangul.png"


if __name__ == "__main__":
    main()
