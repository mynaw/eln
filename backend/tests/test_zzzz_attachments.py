# -*- coding: utf-8 -*-
"""附件存在性判定（相对路径）与 inline 打开回归。

沿用 test_security 建立的临时库/临时 ELN_DATA，不碰生产库。
"""
from __future__ import annotations

import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if not os.environ.get("ELN_DB"):
    TMP = Path(tempfile.mkdtemp(prefix="eln2-att-"))
    from _eln_tmp import track_temp as _track_temp
    _track_temp(TMP)
    os.environ["ELN_DATA"] = str(TMP / "data")
    os.environ["ELN_DB"] = str(TMP / "data" / "eln.db")
    os.environ["ELN_AUTH"] = "0"
    if str(ROOT / "backend") not in sys.path:
        sys.path.insert(0, str(ROOT / "backend"))

from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402
from app.service import open_store  # noqa: E402


class AttachmentInlineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = TestClient(app)

    def test_relative_path_exists_and_inline_open(self):
        with open_store() as (st, _):
            rid = st.conn.execute(
                "INSERT INTO reactions(title) VALUES ('__attach_probe__')"
            ).lastrowid
            rel = f"__probe_dir__/sample.pdf"
            raw = f"__probe_dir__/sample.raw"
            aid_pdf = st.conn.execute(
                "INSERT INTO attachments(owner_type, owner_id, kind, title, path) "
                "VALUES ('reaction',?,?,?,?)",
                (rid, "PDF", "sample.pdf", rel),
            ).lastrowid
            aid_raw = st.conn.execute(
                "INSERT INTO attachments(owner_type, owner_id, kind, title, path) "
                "VALUES ('reaction',?,?,?,?)",
                (rid, "RAW", "sample.raw", raw),
            ).lastrowid
            st.conn.commit()

        attach_dir = Path(os.environ["ELN_DATA"]) / "attachments"
        probe = attach_dir / "__probe_dir__"
        probe.mkdir(parents=True, exist_ok=True)
        pdf_bytes = b"%PDF-1.4\n%%EOF\n"
        (probe / "sample.pdf").write_bytes(pdf_bytes)
        (probe / "sample.raw").write_bytes(b"RAW-DATA")
        try:
            r = self.client.get(f"/api/reactions/{rid}")
            self.assertEqual(r.status_code, 200)
            atts = {a["id"]: a for a in r.json()["attachments"]}
            self.assertTrue(atts[aid_pdf]["exists"])
            self.assertEqual(atts[aid_pdf]["size"], len(pdf_bytes))
            self.assertTrue(atts[aid_raw]["exists"])

            r_pdf = self.client.get(f"/api/attachment/{aid_pdf}")
            self.assertEqual(r_pdf.status_code, 200)
            self.assertIn("inline", r_pdf.headers.get("content-disposition", ""))
            self.assertEqual(r_pdf.headers.get("x-content-type-options"), "nosniff")

            r_raw = self.client.get(f"/api/attachment/{aid_raw}")
            self.assertEqual(r_raw.status_code, 200)
            self.assertIn("attachment", r_raw.headers.get("content-disposition", ""))
        finally:
            shutil.rmtree(probe, ignore_errors=True)
            with open_store() as (st, _):
                st.conn.execute("DELETE FROM attachments WHERE owner_id=?", (rid,))
                st.conn.execute("DELETE FROM reactions WHERE id=?", (rid,))
                st.conn.commit()


if __name__ == "__main__":
    unittest.main()
