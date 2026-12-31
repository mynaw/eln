# -*- coding: utf-8 -*-
"""导出时记录备注（reactions/samples.note）必须输出，且位于文档最后。"""
from __future__ import annotations

import json
import shutil
import tempfile
import unittest
from pathlib import Path

import docx
import pymupdf

from app.service import src_import

rx = src_import("recexport")
pk = src_import("packexport")
Store = src_import("store").Store


def _page(note: str = "备注正文XYZ") -> dict:
    return {
        "title": "备注导出测试", "kind": "反应", "created": "2026-12-28T19:30+08:00",
        "exported_at": "2026-12-28T19:45+08:00",
        "fields": [("编号", "7-61"), ("条件", "POCl3")],
        "image_png": b"", "image_svg": "", "image_caption": "",
        "comps": None, "summary": "", "procedure": "反应操作摘要OP",
        "blocks": [{"kind": "text", "text": "实验笔记块BLK",
                    "created": "2026-12-28T19:34+08:00", "updated": ""}],
        "note": note,
        "att_paths": [["谱图.pdf", "/tmp/谱图.pdf"]],
        "attachments": [],
    }


class NoteExportTests(unittest.TestCase):
    def setUp(self):
        self.td = Path(tempfile.mkdtemp(prefix="eln2-note-"))
        self.st = Store(path=str(self.td / "t.db"), attach_dir=str(self.td / "att"))

    def tearDown(self):
        try:
            self.st.conn.close()
        finally:
            shutil.rmtree(self.td, ignore_errors=True)

    def test_gather_note_not_in_fields(self):
        sid = self.st.add_sample(name="备注药剂", note="药剂备注A")
        rid = self.st.add_reaction(title="备注反应", note="反应备注B")
        sp = rx.gather(self.st, "sample", sid)
        rp = rx.gather(self.st, "reaction", rid)
        self.assertEqual(sp["note"], "药剂备注A")
        self.assertEqual(rp["note"], "反应备注B")
        self.assertFalse(any(k == "备注" for k, _ in sp["fields"]))
        self.assertFalse(any(k == "备注" for k, _ in rp["fields"]))

    def test_pdf_note_is_last_after_attachments(self):
        page = _page()
        out = str(self.td / "n.pdf")
        rx.build_pdf(page, out)
        d = pymupdf.open(out)
        try:
            text = "\n".join(p.get_text() for p in d)
        finally:
            d.close()
        self.assertIn("备注正文XYZ", text)
        i_note = text.index("备注正文XYZ")
        i_blk = text.index("实验笔记块BLK")
        i_op = text.index("反应操作摘要OP")
        i_att = text.index("谱图.pdf")
        self.assertGreater(i_note, i_blk)
        self.assertGreater(i_note, i_op)
        self.assertGreater(i_note, i_att)
        # 备注只出现一次（不在顶部字段表里重复）
        self.assertEqual(text.count("备注正文XYZ"), 1)

    def test_docx_note_is_last(self):
        page = _page()
        out = str(self.td / "n.docx")
        rx.build_docx(page, out)
        doc = docx.Document(out)
        paras = [p.text.strip() for p in doc.paragraphs if p.text.strip()]
        self.assertIn("备注正文XYZ", paras)
        # 备注标题与正文位于最后（附件之后）
        self.assertEqual(paras[-1], "备注正文XYZ")
        self.assertEqual(paras[-2], "备注")
        self.assertGreater(paras.index("备注正文XYZ"), paras.index("实验笔记块BLK"))
        self.assertGreater(paras.index("备注"), paras.index("附件"))
        self.assertEqual(paras.count("备注正文XYZ"), 1)

    def test_markdown_note_is_last_and_not_in_field_table(self):
        rid = self.st.add_reaction(title="MD备注反应", note="MD备注正文K")
        self.st.add_block("reaction", rid, "text",
                          json.dumps({"md": "MD笔记块B"}, ensure_ascii=False), 0)
        pkg = pk.gather(self.st, "reaction", rid)
        md = pk.record_markdown(pkg)
        # 只核对正文（frontmatter 仍保留结构化 note 元数据，不算正文展示）
        lines = md.splitlines()
        close = next(i for i in range(1, len(lines)) if lines[i].strip() == "---")
        body = "\n".join(lines[close + 1:])
        self.assertIn("## 备注", body)
        self.assertIn("MD备注正文K", body)
        self.assertEqual(body.count("MD备注正文K"), 1)
        self.assertNotIn("| note |", body)
        i_note = body.index("## 备注")
        i_blk = body.index("## 笔记")
        i_foot = body.index("*导出于")
        self.assertGreater(i_note, i_blk)
        self.assertLess(i_note, i_foot)


if __name__ == "__main__":
    unittest.main()
