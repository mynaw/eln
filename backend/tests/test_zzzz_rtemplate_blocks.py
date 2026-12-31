# -*- coding: utf-8 -*-
"""回归：反应模板块内容保真（隔离临时 DB）。

背景：新模板把笔记块完整 content 对象存进模板（2026-12-25），
应用时 text/chem/step/table/calc 都要原样还原，不能再丢 body/rows/expr 等字段。
旧模板里 content 仍是纯字符串，也要按 kind 映射到对应主字段（不能一律塞 md）。
"""
from __future__ import annotations

import os
import shutil
import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from _eln_tmp import track_temp

from app.main import app


class RTemplateBlocksTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="eln2-rtpl-"))
        track_temp(self.tmp)          # 即使 tearDown 时 worker 线程还占着库，退出时兜底清理
        self.old_db = os.environ.get("ELN_DB")
        self.old_data = os.environ.get("ELN_DATA")
        os.environ["ELN_DB"] = str(self.tmp / "eln.db")
        os.environ["ELN_DATA"] = str(self.tmp / "data")
        (self.tmp / "data").mkdir()
        self.client = TestClient(app)

    def tearDown(self):
        if self.old_db is None:
            os.environ.pop("ELN_DB", None)
        else:
            os.environ["ELN_DB"] = self.old_db
        if self.old_data is None:
            os.environ.pop("ELN_DATA", None)
        else:
            os.environ["ELN_DATA"] = self.old_data
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _apply(self, name: str, blocks: list[dict], title: str = "应用模板测试") -> dict:
        r = self.client.post("/api/rtemplates", json={
            "name": name, "conditions": "80℃", "components": [],
            "blocks": blocks,
        })
        self.assertEqual(r.status_code, 200, r.text)
        tid = r.json()["id"]
        a = self.client.post(f"/api/rtemplates/{tid}/apply", json={"title": title})
        self.assertEqual(a.status_code, 200, a.text)
        rid = a.json()["id"]
        d = self.client.get(f"/api/reactions/{rid}")
        self.assertEqual(d.status_code, 200, d.text)
        return d.json()

    def test_full_block_objects_roundtrip(self):
        blocks = [
            {"kind": "text", "content": {"md": "**氮气保护**下加料"}},
            {"kind": "chem", "content": {"smiles": "CCO", "caption": "乙醇"}},
            {"kind": "step", "content": {"title": "加料", "time": "10:00",
                                         "body": "分批加入", "done": True}},
            {"kind": "table", "content": {"cols": ["sub", "eq"],
                                          "rows": [["7-52-1", "1.2"], ["DBU", "2"]]}},
            {"kind": "calc", "content": {"expr": "7.0 / 355.10", "note": "1.98 mmol"}},
        ]
        detail = self._apply("块保真模板", blocks)
        got = detail["blocks"]
        self.assertEqual(len(got), len(blocks))
        for want, have in zip(blocks, got):
            self.assertEqual(have["kind"], want["kind"])
            self.assertEqual(have["content"], want["content"],
                             f"{want['kind']} 块内容没有保真：{have['content']}")

    def test_legacy_string_blocks_map_by_kind(self):
        """旧模板 content 是字符串：text→md、chem→smiles、step→title、calc→expr。"""
        detail = self._apply("旧格式块模板", [
            {"kind": "text", "content": "氮气保护下加热"},
            {"kind": "chem", "content": "CCO"},
            {"kind": "step", "content": "滴加"},
            {"kind": "calc", "content": "1+1"},
        ], title="旧块应用")
        by_kind = {b["kind"]: b["content"] for b in detail["blocks"]}
        self.assertEqual(by_kind["text"], {"md": "氮气保护下加热"})
        self.assertEqual(by_kind["chem"], {"smiles": "CCO", "caption": ""})
        self.assertEqual(by_kind["step"],
                         {"title": "滴加", "time": "", "body": "", "done": False})
        self.assertEqual(by_kind["calc"], {"expr": "1+1", "note": ""})

    def test_missing_blocks_still_apply(self):
        """没带 blocks 的模板（既有行为）仍能应用，条件与标题正常。"""
        detail = self._apply("无块模板", [], title="无块应用")
        self.assertEqual(detail["record"]["title"], "无块应用")
        self.assertEqual(detail["record"]["conditions"], "80℃")
        self.assertEqual(detail["blocks"], [])


if __name__ == "__main__":
    unittest.main()
