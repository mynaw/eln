# -*- coding: utf-8 -*-
"""导出（PDF/DOCX）笔记块时间回归：每块带「创建时间」（及步骤用时），对齐界面显示。"""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

import docx
import pymupdf

from app.service import src_import

rx = src_import("recexport")


def _page(blocks: list[dict]) -> dict:
    return {
        "title": "块时间测试", "kind": "反应", "created": "2026-12-28T19:30+08:00",
        "exported_at": "2026-12-28T19:45+08:00",
        "fields": [], "image_png": b"", "image_svg": "", "image_caption": "",
        "comps": None, "summary": "", "procedure": "", "blocks": blocks,
        "note": "", "attachments": [], "att_paths": [],
    }


class BlockTimeExportTests(unittest.TestCase):
    def test_block_meta_formats_duration_and_created(self):
        self.assertEqual(
            rx._block_meta({"duration": "2 h", "created": "2026-12-28T19:34+08:00"}),
            "用时：2 h · 创建 2026-12-28 19:34")
        self.assertEqual(rx._block_meta({"created": "2026-12-28T19:39+08:00"}),
                         "创建 2026-12-28 19:39")
        self.assertEqual(rx._block_meta({"created": "2026-12-14 18:02"}),
                         "创建 2026-12-14 18:02")
        self.assertEqual(rx._block_meta({}), "")

    def test_blocks_view_keeps_created(self):
        class FakeStore:
            def blocks(self, owner_type, oid):
                return [
                    {"kind": "text", "content": '{"md": "第一步"}',
                     "created": "2026-12-28T19:34+08:00", "updated": "2026-12-28T19:34+08:00"},
                    {"kind": "step", "content": '{"title": "加料", "time": "2 h", "body": "搅拌"}',
                     "created": "2026-12-28T19:35+08:00", "updated": "2026-12-28T19:36+08:00"},
                ]

        items = rx._blocks_view(FakeStore(), "reaction", 1)
        self.assertEqual([b["kind"] for b in items], ["text", "step"])
        self.assertTrue(all(b["created"].startswith("2026-12-28T19:3") for b in items))
        self.assertEqual(items[1]["duration"], "2 h")

    def test_pdf_and_docx_include_block_time(self):
        blocks = [
            {"kind": "text", "text": "王强：7-61溶于DCM。",
             "created": "2026-12-28T19:34+08:00", "updated": ""},
            {"kind": "step", "head": "步骤 1 · 加料", "body": "搅拌 2 h", "duration": "2 h",
             "text": "步骤 1 · 加料\n用时：2 h\n搅拌 2 h",
             "created": "2026-12-28T19:39+08:00", "updated": ""},
            {"kind": "chem", "text": "结构式 · CCO",
             "created": "2026-12-28T19:40+08:00", "updated": ""},
            {"kind": "table", "cols": ["试剂", "当量"], "rows": [["三氮唑", "11"]],
             "created": "2026-12-28T19:41+08:00", "updated": ""},
            {"kind": "calc", "text": "180/590.7\n→ 0.305 mmol",
             "created": "2026-12-28T19:42+08:00", "updated": ""},
        ]
        page = _page(blocks)
        with tempfile.TemporaryDirectory() as td:
            pdf_path = str(Path(td) / "t.pdf")
            docx_path = str(Path(td) / "t.docx")
            rx.build_pdf(page, pdf_path)
            rx.build_docx(page, docx_path)
            d = pymupdf.open(pdf_path)
            pdf_text = "\n".join(p.get_text() for p in d)
            d.close()
            for ts in ("19:34", "19:39", "19:40", "19:41", "19:42"):
                self.assertIn(f"创建 2026-12-28 {ts}", pdf_text)
            self.assertIn("用时：2 h · 创建 2026-12-28 19:39", pdf_text)
            doc = docx.Document(docx_path)
            paras = [p.text for p in doc.paragraphs]
            self.assertIn("创建 2026-12-28 19:34", paras)
            self.assertIn("用时：2 h · 创建 2026-12-28 19:39", paras)
            self.assertIn("创建 2026-12-28 19:40", paras)
            self.assertIn("创建 2026-12-28 19:41", paras)
            self.assertIn("创建 2026-12-28 19:42", paras)

    def test_print_page_block_time_format(self):
        from app import print_api
        self.assertEqual(print_api._fmt_block_time("2026-12-28T19:34+08:00"),
                         "2026-12-28 19:34")
        self.assertEqual(print_api._fmt_block_time("2026-12-14 18:02"),
                         "2026-12-14 18:02")
        self.assertEqual(print_api._fmt_block_time(""), "")

    def test_snapshot_restore_keeps_block_created(self):
        """版本恢复不应把块的创建时间重置为恢复时刻（步骤/笔记时间要保留）。"""
        import json
        import shutil

        Store = src_import("store").Store
        td = Path(tempfile.mkdtemp(prefix="eln2-blktime-"))
        try:
            st = Store(path=str(td / "t.db"), attach_dir=str(td / "att"))
            rid = st.add_reaction(title="块时间恢复")
            st.add_block("reaction", rid, "text", json.dumps({"md": "a"}), 0,
                         created="2026-12-28T19:34+08:00",
                         updated="2026-12-28T19:34+08:00")
            st.add_block("reaction", rid, "step",
                         json.dumps({"title": "加料", "time": "2 h"}, ensure_ascii=False), 1,
                         created="2026-12-28T19:39+08:00",
                         updated="2026-12-28T19:39+08:00")
            st.save_snapshot("reaction", rid, "save")
            st.clear_blocks("reaction", rid)
            st.add_block("reaction", rid, "text", json.dumps({"md": "改"}), 0)
            self.assertTrue(st.restore_snapshot("reaction", rid, "save"))
            rows = st.blocks("reaction", rid)
            self.assertEqual([r["created"] for r in rows],
                             ["2026-12-28T19:34+08:00", "2026-12-28T19:39+08:00"])
            st.conn.close()
        finally:
            shutil.rmtree(td, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
