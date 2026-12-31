# -*- coding: utf-8 -*-
"""Ketcher 画板文本字体回退与 SVG/PNG 修复回归。"""
from __future__ import annotations

import io
import json
import os
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT / "backend" / "vendor" / "elncore") not in sys.path:
    sys.path.insert(0, str(ROOT / "backend" / "vendor" / "elncore"))

import ketcher_svg as ks  # noqa: E402


def _ket(text: str) -> str:
    return json.dumps({"nodes": [{"type": "text", "paragraphs": [
        {"parts": [{"text": text}]}]}]}, ensure_ascii=False)


_SVG = (
    '<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" '
    'width="200" height="60">'
    '<defs>'
    '<g id="glyph-0-0"><path d="M 0 0 L 5 0 L 5 -8 L 0 -8 Z"/></g>'
    '<g id="glyph-0-1"><path d="M 1 0 L 6 0 L 6 -8 L 1 -8 Z"/></g>'
    '</defs>'
    '<g fill="rgb(0%,0%,0%)">'
    '<use xlink:href="#glyph-0-1" x="10" y="30"/>'
    '<use xlink:href="#glyph-0-0" x="20" y="30"/>'
    '<use xlink:href="#glyph-0-1" x="28" y="30"/>'
    '<use xlink:href="#glyph-0-0" x="38" y="30"/>'
    '</g></svg>'
)


class KetcherSvgFontTests(unittest.TestCase):
    def test_curated_fonts_and_per_char_fallback(self):
        paths = ks._system_font_paths()
        self.assertGreaterEqual(len(paths), 8)
        self.assertLessEqual(len(paths), 20)
        self.assertTrue(any("msyh" in p for p in paths))
        self.assertTrue(any("seguisym" in p for p in paths))
        for ch in "，℃αβ→∞中×²∶":
            self.assertIsNotNone(ks._resolve_char_font(ch), f"本机未找到字形 {ch!r}")

    def test_full_system_scan_opt_in(self):
        old = os.environ.get("ELN_SCAN_ALL_FONTS")
        try:
            os.environ["ELN_SCAN_ALL_FONTS"] = "1"
            ks._system_font_paths.cache_clear()
            self.assertGreater(len(ks._system_font_paths()), 100)
        finally:
            if old is None:
                os.environ.pop("ELN_SCAN_ALL_FONTS", None)
            else:
                os.environ["ELN_SCAN_ALL_FONTS"] = old
            ks._system_font_paths.cache_clear()

    def test_repair_fullwidth_punctuation_svg(self):
        ket = _ket("A，B，")
        out = ks.repair_ketcher_svg(_SVG, ket)
        self.assertNotEqual(out, _SVG)
        self.assertNotIn('xlink:href="#glyph-0-0"', out)
        self.assertIn("<path d=", out)

    def test_repair_with_ignored_spaces(self):
        # Indigo 丢弃空格：4 个非空格字符对应 4 个 <use>
        ket = _ket("40 ℃，")
        out = ks.repair_ketcher_svg(_SVG, ket)
        self.assertNotEqual(out, _SVG)
        self.assertNotIn('xlink:href="#glyph-0-0"', out)

    def test_repair_png_does_not_crash(self):
        from PIL import Image
        buf = io.BytesIO()
        Image.new("RGB", (200, 60), "white").save(buf, "PNG")
        out = ks.repair_ketcher_png(buf.getvalue(), _ket("40 ℃，1"), _SVG)
        with Image.open(io.BytesIO(out)) as im:
            self.assertEqual(im.size, (200, 60))


if __name__ == "__main__":
    unittest.main()
