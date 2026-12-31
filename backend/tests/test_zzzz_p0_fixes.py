# -*- coding: utf-8 -*-
"""2026-12-30 重跑审查后的 P0 修复回归（API 级）。

覆盖：实际投料自动扣减/回滚/超扣/换样、锁定样品库存保护、二维码标签字段、
过期预警、版本恢复审计、块/集合/锁定等入口的审计记录。
"""
from __future__ import annotations

import base64
import datetime
import io
import os
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if not os.environ.get("ELN_DB"):
    TMP = Path(tempfile.mkdtemp(prefix="eln2-p0fix-"))
    from _eln_tmp import track_temp
    track_temp(TMP)
    os.environ["ELN_DATA"] = str(TMP / "data")
    os.environ["ELN_DB"] = str(TMP / "data" / "eln.db")
    os.environ["ELN_AUTH"] = "0"
    if str(ROOT / "backend") not in sys.path:
        sys.path.insert(0, str(ROOT / "backend"))

from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402


class P0FixesTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = TestClient(app)

    def _sample(self, name: str, **kw) -> int:
        r = self.client.post("/api/samples", json={"name": name, "amount": 10, "unit": "g", **kw})
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()["id"]

    def _reaction(self, title: str) -> int:
        r = self.client.post("/api/reactions", json={"title": title})
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()["id"]

    def _audit_rows(self, *, action: str | None = None,
                    kind: str | None = None, limit: int = 200) -> list[dict]:
        """直接读库核对审计记录（界面/HTTP 已不暴露审计读取入口）。"""
        where, params = [], []
        if action:
            where.append("action=?")
            params.append(action)
        if kind:
            where.append("kind=?")
            params.append(kind)
        sql = ("SELECT * FROM audit_log" + (" WHERE " + " AND ".join(where) if where else "")
               + " ORDER BY id DESC LIMIT ?")
        con = sqlite3.connect(os.environ["ELN_DB"])
        con.row_factory = sqlite3.Row
        try:
            return [dict(r) for r in con.execute(sql, tuple(params) + (limit,)).fetchall()]
        finally:
            con.close()

    def _amount(self, sid: int) -> float:
        return self.client.get(f"/api/samples/{sid}").json()["record"]["amount"]

    def test_component_actual_deduction_reconciles(self):
        sid = self._sample("__p0fix_actual__", amount=10)
        rid = self._reaction("__p0fix_actual_rxn__")
        try:
            r = self.client.post(f"/api/reactions/{rid}/components", json={
                "role": "反应物", "label": "x", "sample_id": sid, "actual": 4,
            })
            self.assertEqual(r.status_code, 200, r.text)
            cid = r.json()["id"]
            self.assertAlmostEqual(self._amount(sid), 6.0)
            r = self.client.patch(f"/api/components/{cid}", json={"actual": 2})
            self.assertEqual(r.status_code, 200, r.text)
            self.assertAlmostEqual(self._amount(sid), 8.0)
            # 清空 actual 不能悄悄保留此前的扣减
            r = self.client.patch(f"/api/components/{cid}", json={"actual": 0})
            self.assertEqual(r.status_code, 200, r.text)
            self.assertAlmostEqual(self._amount(sid), 10.0)
            r = self.client.patch(f"/api/components/{cid}", json={"actual": 4})
            self.assertEqual(r.status_code, 200, r.text)
            self.assertAlmostEqual(self._amount(sid), 6.0)
            # 删除带 actual 的组分要冲销
            r = self.client.delete(f"/api/components/{cid}")
            self.assertEqual(r.status_code, 200, r.text)
            self.assertAlmostEqual(self._amount(sid), 10.0)
        finally:
            self.client.delete(f"/api/reactions/{rid}")
            self.client.delete(f"/api/samples/{sid}")

    def test_over_deduct_and_sample_swap(self):
        # 超库存：只扣真实存在的 5g；实际从 8 改 2 不能补成 6g
        sid = self._sample("__p0fix_over__", amount=5)
        rid = self._reaction("__p0fix_over_rxn__")
        try:
            r = self.client.post(f"/api/reactions/{rid}/components", json={
                "role": "反应物", "label": "x", "sample_id": sid, "actual": 8,
            })
            self.assertEqual(r.status_code, 200, r.text)
            cid = r.json()["id"]
            self.assertAlmostEqual(self._amount(sid), 0.0)
            cons = self.client.get(f"/api/inventory/consumption?sample_id={sid}").json()["items"]
            self.assertEqual(cons[0]["deducted"], 5.0)
            r = self.client.patch(f"/api/components/{cid}", json={"actual": 2})
            self.assertEqual(r.status_code, 200, r.text)
            self.assertAlmostEqual(self._amount(sid), 3.0)
            self.assertLessEqual(self._amount(sid), 5.0)
        finally:
            self.client.delete(f"/api/reactions/{rid}")
            self.client.delete(f"/api/samples/{sid}")

        # 换关联样品：旧样品回补，新样品重新扣
        a = self._sample("__p0fix_swap_a__", amount=10)
        b = self._sample("__p0fix_swap_b__", amount=10)
        rid = self._reaction("__p0fix_swap_rxn__")
        try:
            r = self.client.post(f"/api/reactions/{rid}/components", json={
                "role": "反应物", "label": "x", "sample_id": a, "actual": 3,
            })
            self.assertEqual(r.status_code, 200, r.text)
            cid = r.json()["id"]
            self.assertAlmostEqual(self._amount(a), 7.0)
            r = self.client.patch(f"/api/components/{cid}", json={"sample_id": b})
            self.assertEqual(r.status_code, 200, r.text)
            self.assertAlmostEqual(self._amount(a), 10.0)
            self.assertAlmostEqual(self._amount(b), 7.0)
            self.client.delete(f"/api/components/{cid}")
            self.assertAlmostEqual(self._amount(b), 10.0)
        finally:
            self.client.delete(f"/api/reactions/{rid}")
            self.client.delete(f"/api/samples/{a}")
            self.client.delete(f"/api/samples/{b}")

    def test_locked_sample_cannot_be_changed_by_inventory(self):
        sid = self._sample("__p0fix_lock__", amount=10)
        rid = self._reaction("__p0fix_lock_rxn__")
        try:
            r = self.client.post("/api/lock", json={"kind": "sample", "id": sid, "locked": True})
            self.assertEqual(r.status_code, 200, r.text)
            r = self.client.post("/api/inventory/consume",
                                 json={"sample_id": sid, "amount": 3, "unit": "g"})
            self.assertEqual(r.status_code, 423, r.text)
            self.assertAlmostEqual(self._amount(sid), 10.0)
            r = self.client.post(f"/api/reactions/{rid}/components", json={
                "role": "反应物", "label": "x", "sample_id": sid, "actual": 2,
            })
            self.assertEqual(r.status_code, 423, r.text)
            self.assertAlmostEqual(self._amount(sid), 10.0)
            self.assertEqual(self.client.get(f"/api/reactions/{rid}").json()["comps"], [])
            # 解锁后恢复正常
            self.client.post("/api/lock", json={"kind": "sample", "id": sid, "locked": False})
            r = self.client.post("/api/inventory/consume",
                                 json={"sample_id": sid, "amount": 3, "unit": "g"})
            self.assertEqual(r.status_code, 200, r.text)
            self.assertAlmostEqual(self._amount(sid), 7.0)
        finally:
            self.client.post("/api/lock", json={"kind": "sample", "id": sid, "locked": False})
            self.client.delete(f"/api/reactions/{rid}")
            self.client.delete(f"/api/samples/{sid}")

    def test_qr_barcode_label_fields_persist_and_render(self):
        original = self.client.get("/api/print/settings").json()
        saved_keys = ("preset", "copies", "fields", "include_structure",
                      "a4_structure", "custom_w", "custom_h")
        body = {k: original.get(k) for k in saved_keys}
        body["fields"] = ["code", "qr", "barcode"]
        body["include_structure"] = True
        sid = self._sample("__p0fix_label__", smiles="CCO")
        try:
            r = self.client.put("/api/print/settings", json=body)
            self.assertEqual(r.status_code, 200, r.text)
            self.assertEqual(r.json().get("fields"), ["code", "qr", "barcode"])
            now = self.client.get("/api/print/settings").json()
            self.assertEqual(now.get("fields"), ["code", "qr", "barcode"])
            r = self.client.get(f"/api/print/label/sample/{sid}.pdf")
            self.assertEqual(r.status_code, 200, r.text[:200])
            self.assertTrue(r.content.startswith(b"%PDF"))
            self.assertGreater(len(r.content), 1000)
            # 标签码弹窗放大后的尺寸（520）必须被接收
            r = self.client.get(f"/api/barcode/sample/{sid}?size=520")
            self.assertEqual(r.status_code, 200)
            self.assertIn(b"<svg", r.content)
        finally:
            restore = {k: original.get(k) for k in saved_keys}
            self.client.put("/api/print/settings", json=restore)
            self.client.delete(f"/api/samples/{sid}")

    def test_expired_alert_and_restore_audit(self):
        yesterday = (datetime.date.today() - datetime.timedelta(days=1)).isoformat()
        sid = self._sample("__p0fix_expired__", expiry_date=yesterday, stock_min="1 g")
        try:
            al = self.client.get("/api/inventory/alerts?days=30").json()
            self.assertIn(sid, {x.get("id") for x in al.get("expired", [])})
            self.assertNotIn(sid, {x.get("id") for x in al.get("expiring", [])})
            # 版本恢复必须写一条 restore 审计
            r = self.client.patch(f"/api/samples/{sid}", json={"name": "__p0fix_expired_v2__"})
            self.assertEqual(r.status_code, 200, r.text)
            r = self.client.post(f"/api/versions/sample/{sid}/restore", json={"which": "save"})
            self.assertEqual(r.status_code, 200, r.text)
            rows = self._audit_rows(action="restore", kind="sample", limit=100)
            self.assertTrue(any(x.get("oid") == sid for x in rows), rows[:2])
        finally:
            self.client.delete(f"/api/samples/{sid}")

    def test_other_mutations_are_audited(self):
        sid = self._sample("__p0fix_audit_src__", smiles="CCO")
        rid = self._reaction("__p0fix_audit_rxn__")
        bid = None
        try:
            # 块
            r = self.client.post("/api/blocks", json={
                "owner_type": "sample", "owner_id": sid, "kind": "text",
                "content": {"md": "审计块"},
            })
            self.assertEqual(r.status_code, 200, r.text)
            bid = r.json()["id"]
            rows = self._audit_rows(action="create", kind="block", limit=200)
            self.assertTrue(any(x.get("oid") == bid for x in rows))
            # 绘制
            r = self.client.post("/api/drawings", json={
                "owner_type": "sample", "owner_id": sid, "kind": "structure",
                "title": "审计绘制", "smiles": "CCO",
            })
            self.assertEqual(r.status_code, 200, r.text)
            did = r.json()["id"]
            rows = self._audit_rows(action="create", kind="drawing", limit=200)
            self.assertTrue(any(x.get("oid") == did for x in rows))
            self.assertEqual(self.client.delete(f"/api/drawings/{did}").status_code, 200)
            # 附件（base64 小文件）
            r = self.client.post("/api/attachments", json={
                "owner_type": "sample", "owner_id": sid, "name": "audit.txt",
                "kind": "其他", "b64": base64.b64encode(b"hello").decode(),
            })
            self.assertEqual(r.status_code, 200, r.text)
            aid = r.json()["id"]
            rows = self._audit_rows(action="create", kind="attachment", limit=200)
            self.assertTrue(any(x.get("oid") == aid for x in rows))
            self.assertEqual(self.client.delete(f"/api/attachments/{aid}").status_code, 200)
            rows = self._audit_rows(action="delete", kind="attachment", limit=200)
            self.assertTrue(any(x.get("oid") == aid for x in rows))
            # 集合
            r = self.client.post("/api/collections", json={"name": "__p0fix_audit_coll__"})
            self.assertEqual(r.status_code, 200, r.text)
            cid = r.json()["id"]
            rows = self._audit_rows(action="create", kind="collection", limit=200)
            self.assertTrue(any(x.get("oid") == cid for x in rows))
            self.assertEqual(self.client.delete(f"/api/collections/{cid}").status_code, 200)
            # 定稿锁
            r = self.client.post("/api/lock", json={"kind": "sample", "id": sid, "locked": True})
            self.assertEqual(r.status_code, 200, r.text)
            rows = self._audit_rows(action="lock", kind="sample", limit=200)
            self.assertTrue(any(x.get("oid") == sid for x in rows))
            self.client.post("/api/lock", json={"kind": "sample", "id": sid, "locked": False})
            # 另存分支
            r = self.client.post(f"/api/reactions/{rid}/branch")
            self.assertEqual(r.status_code, 200, r.text)
            nid = r.json()["id"]
            rows = self._audit_rows(action="branch", kind="reaction", limit=200)
            self.assertTrue(any(x.get("oid") == nid for x in rows))
            self.client.delete(f"/api/reactions/{nid}")
        finally:
            if bid:
                self.client.delete(f"/api/blocks/{bid}")
            self.client.post("/api/lock", json={"kind": "sample", "id": sid, "locked": False})
            self.client.delete(f"/api/reactions/{rid}")
            self.client.delete(f"/api/samples/{sid}")


if __name__ == "__main__":
    unittest.main()
