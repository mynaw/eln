# -*- coding: utf-8 -*-
"""回归：报告中的 PDF 反应式中文、理论产量、附件路径三项修复。"""
from __future__ import annotations

import base64
import json
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if not os.environ.get("ELN_DB"):
    TMP = Path(tempfile.mkdtemp(prefix="eln2-export-fixes-"))
    from _eln_tmp import track_temp as _track_temp
    _track_temp(TMP)
    os.environ["ELN_DATA"] = str(TMP / "data")
    os.environ["ELN_DB"] = str(TMP / "data" / "eln.db")
    os.environ["ELN_AUTH"] = "0"
    if str(ROOT / "backend") not in sys.path:
        sys.path.insert(0, str(ROOT / "backend"))

from fastapi.testclient import TestClient  # noqa: E402

from app import service  # noqa: E402
from app.main import app  # noqa: E402
from app.service import open_store  # noqa: E402

stoich = service.src_import("stoich")
recexport = service.src_import("recexport")
ketcher_svg = service.src_import("ketcher_svg")


class YieldReportFixes(unittest.TestCase):
    def _rows(self):
        # 对应 124-三氮唑 (反应 #22)：7-61 0.30 mmol、POCl3 5 当量 1.49 mmol。
        return [
            {"id": 89, "role": "反应物", "label": "7-61", "amount": 181.29,
             "unit": "mg", "equivalents": 1.0, "mw": 606.698},
            {"id": 90, "role": "产物", "label": "7-62", "amount": None,
             "unit": "g", "equivalents": None, "mw": 659.766},
            {"id": 91, "role": "反应物", "label": "吡啶", "amount": 260.0,
             "unit": "mg", "equivalents": 11.0, "mw": 79.102},
            {"id": 92, "role": "反应物", "label": "1,2,4-三氮唑", "amount": 227.02,
             "unit": "mg", "equivalents": 11.0, "mw": 69.067},
            {"id": 93, "role": "反应物", "label": "POCl3", "amount": 229.08,
             "unit": "mg", "equivalents": 5.0, "mw": 153.332},
        ]

    def test_limiting_reagent_is_normalised_by_equivalents(self):
        rep = stoich.yield_report(self._rows())
        self.assertIsNotNone(rep["limiting"])
        self.assertEqual(rep["limiting"]["label"], "POCl3")
        item = rep["items"][0]
        self.assertAlmostEqual(item["theo_g"], 0.19715, delta=0.001)
        summary = stoich.summary_text(self._rows())
        self.assertIn("理论 7-62 0.20 g", summary)
        self.assertNotIn("0.99 g", summary)

    def test_product_equivalents_still_multiply(self):
        rows = self._rows()
        rows[1]["equivalents"] = 2.0
        rep = stoich.yield_report(rows)
        self.assertAlmostEqual(rep["items"][0]["theo_g"], 0.39430, delta=0.001)

    def test_yield_from_mass_respects_non_default_base_eq(self):
        rows = [
            {"id": 1, "role": "反应物", "amount": 0.2, "unit": "g",
             "equivalents": 2.0, "mw": 100.0},
            {"id": 2, "role": "产物", "mw": 50.0, "equivalents": 1.0},
        ]
        res = stoich.yield_from_mass(rows, 0.025, 50.0, base_eq=2.0)
        self.assertTrue(res["ok"])
        self.assertAlmostEqual(res["theo_g"], 0.05, places=6)
        self.assertAlmostEqual(res["pct"], 50.0, places=3)


class KetcherSvgFixes(unittest.TestCase):
    def _synthetic(self):
        svg = (
            '<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" '
            'width="80" height="30" viewBox="0 0 80 30"><defs>'
            '<g id="glyph-0-0"><path d="M 1 0 L 1 -9 L 6 -9 L 6 0 Z"/></g>'
            '<g id="glyph-0-1"><path d="M 2 0 L 2 -9 L 4 -9 L 4 0 Z"/></g>'
            '</defs><g fill="rgb(0%, 0%, 0%)" fill-opacity="1">'
            '<use xlink:href="#glyph-0-1" x="5" y="20"/>'
            '<use xlink:href="#glyph-0-0" x="15" y="20"/>'
            '<use xlink:href="#glyph-0-0" x="25" y="20"/>'
            '<use xlink:href="#glyph-0-0" x="35" y="20"/>'
            '</g></svg>'
        )
        ket = json.dumps({"root": {"nodes": [{
            "type": "text",
            "paragraphs": [{"parts": [{"text": "X三氮唑", "font": {"size": 15}}]}],
        }]}})
        return svg, ket

    def test_repairs_tofu_line_with_system_cjk_font(self):
        svg, ket = self._synthetic()
        fixed = ketcher_svg.repair_ketcher_svg(svg, ket)
        self.assertNotEqual(fixed, svg)
        self.assertNotIn('<use xlink:href="#glyph-0-0"', fixed)
        self.assertIn('transform="translate(', fixed)
        self.assertGreaterEqual(fixed.count('<path d="M'), 4)

    def test_leaves_clean_svg_unchanged(self):
        svg, _ = self._synthetic()
        no_tofu = re.sub(r'xlink:href="#glyph-0-0"', 'xlink:href="#glyph-0-1"', svg)
        # 无 .notdef 使用，只有正常字形，原样返回
        self.assertEqual(ketcher_svg.repair_ketcher_svg(no_tofu, "{}"), no_tofu)

    def test_repairs_tofu_png_fallback(self):
        from PIL import Image, ImageDraw
        import io

        svg, ket = self._synthetic()
        im = Image.new("RGBA", (80, 30), (255, 255, 255, 255))
        d = ImageDraw.Draw(im)
        # 模拟 Ketcher 画出的 .notdef 空框 + 普通字形
        d.rectangle([5, 12, 9, 20], fill=(0, 0, 0, 255))
        for x in (15, 25, 35):
            d.rectangle([x, 11, x + 6, 20], fill=(0, 0, 0, 255))
        buf = io.BytesIO()
        im.save(buf, "PNG")
        png = buf.getvalue()
        fixed = ketcher_svg.repair_ketcher_png(png, ket, svg)
        self.assertNotEqual(fixed, png)
        self.assertEqual(Image.open(io.BytesIO(fixed)).size, (80, 30))

    def test_api_drawings_and_pdf_gather_return_repaired_svg(self):
        client = TestClient(app)
        rid = client.post("/api/reactions", json={"title": "__export_中文__"}).json()["id"]
        svg, ket = self._synthetic()
        did = client.post("/api/drawings", json={
            "owner_type": "reaction", "owner_id": rid, "title": "反应式",
            "kind": "scheme", "smiles": "CCO>>CCC", "data": "",
            "ket": ket, "svg": svg, "png": "",
        }).json()["id"]
        try:
            detail = client.get(f"/api/reactions/{rid}").json()
            got = next(d for d in detail["drawings"] if d["id"] == did)
            self.assertNotIn('<use xlink:href="#glyph-0-0"', got["svg"])
            with open_store() as (st, _):
                page = recexport.gather(st, "reaction", rid, att_paths=True)
            self.assertIn('<path d="M', page["image_svg"])
            self.assertNotIn('<use xlink:href="#glyph-0-0"', page["image_svg"])
        finally:
            client.delete(f"/api/drawings/{did}")
            client.delete(f"/api/reactions/{rid}")


class AttachmentPathPrintFixes(unittest.TestCase):
    def test_gather_and_pdf_print_absolute_attachment_path(self):
        import pymupdf
        client = TestClient(app)
        rid = client.post("/api/reactions", json={"title": "__attach_path__"}).json()["id"]
        try:
            r = client.post("/api/attachments", json={
                "owner_type": "reaction", "owner_id": rid,
                "name": "中文附件.txt",
                "b64": base64.b64encode(b"attachment path test").decode(),
            })
            self.assertEqual(r.status_code, 200, r.text)
            with open_store() as (st, _):
                page = recexport.gather(st, "reaction", rid, att_paths=True)
            self.assertEqual(len(page["att_paths"]), 1)
            nm, resolved = page["att_paths"][0]
            self.assertEqual(nm, "中文附件.txt")
            self.assertTrue(os.path.isabs(resolved), resolved)
            self.assertTrue(Path(resolved).is_file(), resolved)
            expected = Path(resolved).name
            with tempfile.TemporaryDirectory(prefix="eln2-attpath-") as td:
                path = Path(td) / "a.pdf"
                recexport.build_pdf(page, str(path))
                doc = pymupdf.open(path)
                try:
                    compact = re.sub(r"\s+", "", doc[0].get_text())
                finally:
                    doc.close()
                self.assertIn(re.sub(r"\s+", "", resolved), compact)
                self.assertIn(expected, compact)
        finally:
            client.delete(f"/api/reactions/{rid}")


if __name__ == "__main__":
    unittest.main()
