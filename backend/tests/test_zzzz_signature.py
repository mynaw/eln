# -*- coding: utf-8 -*-
"""导出文件右下角电子签名回归：仅反应生效、「实验人：签名」+「实验日期：YYYY-MM-DD」。"""
from __future__ import annotations

import io
import os
import re
import tempfile
import unittest
import zipfile
from pathlib import Path

import pymupdf
from fpdf import FPDF

from app.service import src_import

sig = src_import("doc_signature")
rx = src_import("recexport")
schema = src_import("store_schema")


def _sample_page(kind: str = "反应", created: str = "2026-11-11T18:45+08:00") -> dict:
    return {
        "title": "签名测试", "kind": kind, "created": created,
        "exported_at": "2026-12-27T15:00+08:00",
        "fields": [], "image_png": b"", "image_svg": "", "image_caption": "",
        "comps": None, "summary": "", "procedure": "", "blocks": [],
        "note": "", "attachments": [], "att_paths": [],
    }


class DocSignatureTests(unittest.TestCase):
    def test_assets_exist(self):
        ps = sig.paths()
        self.assertEqual(len(ps), 2)
        for p in ps:
            self.assertTrue(p.is_file(), f"缺签名素材：{p}")
            self.assertTrue(p.stat().st_size > 1000)

    def test_pdf_every_page_signature_at_bottom_right(self):
        pdf = FPDF(format="A4")
        pdf.set_margins(16, 14, 16)
        fam, _ = rx._pdf_fonts(pdf)
        for _ in range(3):
            pdf.add_page()
            sig.stamp_pdf_page(pdf, fam, "2026-11-11")
        doc = pymupdf.open(stream=pdf.output(), filetype="pdf")
        try:
            self.assertEqual(len(doc), 3)
            for i in range(3):
                ims = doc[i].get_images(full=True)
                self.assertEqual(len(ims), 1, f"第 {i+1} 页缺签名")
                rect = doc[i].get_image_rects(ims[0][0])[0]
                # 右下角：x > 130pt（A4 宽 595），y > 700pt（A4 高 842）
                self.assertGreater(rect.x0, 130)
                self.assertGreater(rect.y0, 700)
                self.assertAlmostEqual(rect.width, 20 / 25.4 * 72, delta=1.5)
                txt = doc[i].get_text()
                self.assertIn("实验人：", txt)
                self.assertIn("实验日期：2026-11-11", txt)
        finally:
            doc.close()

    def test_docx_footer_has_even_odd_signatures_and_date(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "s.docx"
            rx.build_docx(_sample_page(), str(path))
            with zipfile.ZipFile(path) as z:
                names = z.namelist()
                self.assertIn("word/footer1.xml", names)
                self.assertIn("word/footer2.xml", names)
                self.assertIn(b"evenAndOddHeaders", z.read("word/settings.xml"))
                pics = self._footer_pics(z, "word/footer1.xml") + self._footer_pics(z, "word/footer2.xml")
                self.assertEqual(len(pics), 2)
                self.assertNotEqual(pics[0], pics[1])
                self.assertIn("实验人：", z.read("word/footer1.xml").decode("utf-8"))
                self.assertIn("实验日期：2026-11-11", z.read("word/footer1.xml").decode("utf-8"))

    @staticmethod
    def _footer_pics(z: zipfile.ZipFile, footer: str) -> list[str]:
        rels = footer.replace("word/", "word/_rels/") + ".rels"
        if rels not in z.namelist():
            return []
        return re.findall(r'Target="([^"]*media/[^"]+)"', z.read(rels).decode("utf-8"))

    def test_sample_export_has_no_signature(self):
        c = _sample_page(kind="样品")
        with tempfile.TemporaryDirectory() as td:
            pdf_path, docx_path = Path(td) / "s.pdf", Path(td) / "s.docx"
            rx.build_pdf(c, str(pdf_path))
            rx.build_docx(c, str(docx_path))
            doc = pymupdf.open(pdf_path)
            try:
                self.assertEqual(len(doc[0].get_images(full=True)), 0)
                self.assertNotIn("实验人：", doc[0].get_text())
            finally:
                doc.close()
            with zipfile.ZipFile(docx_path) as z:
                self.assertFalse(any("footer" in n for n in z.namelist()))

    def test_date_uses_created_day(self):
        d = schema.fmt_ts("2026-11-11T18:45+08:00", fmt="%Y-%m-%d")
        self.assertEqual(d, "2026-11-11")
        self.assertEqual(schema.fmt_ts("2026-11-11 18:45", fmt="%Y-%m-%d"), "2026-11-11")

    def test_switch_off(self):
        old = os.environ.get("ELN_SIGNATURE")
        os.environ["ELN_SIGNATURE"] = "0"
        try:
            self.assertIsNone(sig.pick())
            pdf = FPDF(format="A4")
            pdf.add_page()
            fam, _ = rx._pdf_fonts(pdf)
            sig.stamp_pdf_page(pdf, fam, "2026-11-11")
            doc = pymupdf.open(stream=pdf.output(), filetype="pdf")
            try:
                self.assertEqual(len(doc[0].get_images(full=True)), 0)
            finally:
                doc.close()
        finally:
            if old is None:
                os.environ.pop("ELN_SIGNATURE", None)
            else:
                os.environ["ELN_SIGNATURE"] = old


if __name__ == "__main__":
    unittest.main()
