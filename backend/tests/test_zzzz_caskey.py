# -*- coding: utf-8 -*-
"""回归：登录页 CAS API Key 更新（格式校验、官方认证、DPAPI 加密、掩码）。

所有写入都在临时 DATA_DIR 内完成，联网校验被 mock，绝不触碰真实 cas_api.enc。
"""
from __future__ import annotations

import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from fastapi.testclient import TestClient

from app import cas_key_api
from app.main import app


class CasKeyTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="eln2-caskey-"))
        self.patches = [
            mock.patch.object(cas_key_api, "DATA_DIR", self.tmp),
            mock.patch.object(cas_key_api, "SIBLING_JSON", self.tmp / "no_sibling.json"),
        ]
        for p in self.patches:
            p.start()
        self.client = TestClient(app)
        self.old_env = os.environ.pop("CAS_API_KEY", None)

    def tearDown(self):
        for p in self.patches:
            p.stop()
        if self.old_env is not None:
            os.environ["CAS_API_KEY"] = self.old_env
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _read_enc(self) -> dict | None:
        import win32crypt

        p = self.tmp / "cas_api.enc"
        if not p.is_file():
            return None
        raw = win32crypt.CryptUnprotectData(p.read_bytes(), None, None, None, 0)[1]
        return json.loads(raw.decode("utf-8-sig"))

    def test_status_and_format_reject(self):
        r = self.client.get("/api/cas-key/status")
        self.assertEqual(r.status_code, 200)
        self.assertIn("format_hint", r.json())
        self.assertFalse(r.json()["configured"])

        for bad in ("", "short", "has space", "含中文", "x" * 257):
            r = self.client.post("/api/cas-key", json={"key": bad})
            self.assertEqual(r.status_code, 400, bad)
            self.assertIn("正确格式", r.json()["detail"])
        self.assertFalse((self.tmp / "cas_api.enc").exists())

    def test_offline_verify_failure_does_not_write(self):
        with mock.patch.object(cas_key_api, "_verify_online",
                               return_value=(False, "Key 无效或已过期（CAS 官方返回 401）")):
            r = self.client.post("/api/cas-key", json={"key": "A" * 40})
        self.assertEqual(r.status_code, 400)
        self.assertIn("无效或已过期", r.json()["detail"])
        self.assertFalse((self.tmp / "cas_api.enc").exists())

    def test_valid_key_encrypted_and_masked(self):
        (self.tmp / "cas_api.enc").write_bytes(b"OLD-BLOB")
        new_key = "AbCdEf" + "0123456789" * 3 + "XYZ"
        with mock.patch.object(cas_key_api, "_verify_online", return_value=(True, "")):
            r = self.client.post("/api/cas-key", json={"key": "  " + new_key + "  "})
        self.assertEqual(r.status_code, 200, r.text)
        body = r.json()
        self.assertTrue(body["ok"])
        self.assertEqual(body["masked"], "AbCd...9XYZ")
        self.assertNotIn(new_key, r.text)

        cfg = self._read_enc()
        self.assertEqual(cfg["key"], new_key)
        self.assertEqual(cfg["url"], cas_key_api.DEFAULT_CFG["url"])
        self.assertEqual(cfg["origin"], cas_key_api.DEFAULT_CFG["origin"])
        self.assertEqual(cfg["provider"], "cascc")
        # 不落明文，且旧密文有备份
        self.assertFalse((self.tmp / "cas_api.json").exists())
        baks = list(self.tmp.glob("cas_api.enc.bak_*"))
        self.assertEqual(len(baks), 1)
        self.assertEqual(baks[0].read_bytes(), b"OLD-BLOB")

        st = self.client.get("/api/cas-key/status").json()
        self.assertEqual(st["masked"], "AbCd...9XYZ")
        self.assertTrue(st["configured"])

    def test_env_override_note(self):
        os.environ["CAS_API_KEY"] = "ENVKEY1234567890"
        with mock.patch.object(cas_key_api, "_verify_online", return_value=(True, "")):
            r = self.client.post("/api/cas-key", json={"key": "N" * 40})
        self.assertEqual(r.status_code, 200)
        self.assertIn("CAS_API_KEY", r.json()["note"])


if __name__ == "__main__":
    unittest.main()
