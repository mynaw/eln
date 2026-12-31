# -*- coding: utf-8 -*-
"""P0 功能回归：审计哈希链、RFC3161、库存扣减/预警、条码二维码。"""
from __future__ import annotations

import atexit
import datetime
import hashlib
import shutil
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "vendor" / "elncore"))
from app import audit  # noqa: E402
import barcode  # noqa: E402
import inventory  # noqa: E402
import rfc3161  # noqa: E402
from store_schema import SCHEMA  # noqa: E402

_TMP = Path(tempfile.mkdtemp(prefix="eln2-p0-"))
atexit.register(lambda: shutil.rmtree(_TMP, ignore_errors=True))


class _Store:
    def __init__(self, conn):
        self.conn = conn

    def one(self, sql, args=()):
        r = self.conn.execute(sql, args).fetchone()
        return dict(r) if r else None


class TestP0Features(unittest.TestCase):
    def setUp(self):
        self.conn = sqlite3.connect(":memory:")
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(SCHEMA)
        self.conn.execute("ALTER TABLE samples ADD COLUMN inchikey TEXT")
        self.st = _Store(self.conn)
        self.conn.execute(
            "INSERT INTO samples (id, name, amount, unit, stock_min, expiry_date, inchikey, location_path) "
            "VALUES (1,'尿嘧啶',20.0,'g','5 g',?,?,'冷藏A/2层/盒03/A1')",
            ((datetime.date.today() + datetime.timedelta(days=10)).isoformat(),
             "ISAKRJDGNUQOIC-UHFFFAOYSA-N"))
        self.conn.commit()

    def tearDown(self):
        self.conn.close()

    def test_audit_hash_chain_and_tamper(self):
        a1 = audit.append(self.conn, "create", "sample", 1, "新建")
        a2 = audit.append(self.conn, "update", "sample", 1, "修改", {"amount": 20}, {"amount": 18})
        v0 = audit.verify(self.conn)
        self.assertEqual((v0["ok"], v0["count"], v0["broken_at"], v0["anchored"]),
                         (True, 2, None, True))
        self.conn.execute("UPDATE audit_log SET summary='篡改' WHERE id=?", (a1,))
        v = audit.verify(self.conn)
        self.assertFalse(v["ok"])
        self.assertEqual(v["broken_at"], a1)

    def test_audit_anchor_detects_tail_delete_and_truncate(self):
        for i in range(3):
            audit.append(self.conn, "update", "sample", 1, f"v{i}")
        self.assertTrue(audit.verify(self.conn)["ok"])
        # 只删尾部：剩余行自身的 prev/hash 链仍然自洽，必须靠锚点发现
        self.conn.execute("DELETE FROM audit_log WHERE id=(SELECT MAX(id) FROM audit_log)")
        self.conn.commit()
        v = audit.verify(self.conn)
        self.assertFalse(v["ok"])
        self.assertEqual(v["count"], 2)
        self.assertIsNotNone(v["broken_at"])
        # 清空整张表同样不能报 ok
        self.conn.execute("DELETE FROM audit_log")
        self.conn.commit()
        v2 = audit.verify(self.conn)
        self.assertFalse(v2["ok"])
        self.assertEqual(v2["count"], 0)

    def test_inventory_consume_and_idempotency(self):
        r1 = inventory.consume(self.st, 1, 1.5, "g", deduct_key="component:9", note="第一次")
        self.assertTrue(r1["ok"])
        self.assertEqual(r1["deducted"], 1.5)
        self.assertAlmostEqual(r1["remaining"], 18.5)
        # 同 key 再报同一个实际用量，不应重复扣减
        r2 = inventory.consume(self.st, 1, 1.5, "g", deduct_key="component:9", note="重复报同一值")
        self.assertEqual(r2["deducted"], 0)
        self.assertAlmostEqual(r2["remaining"], 18.5)
        # 改实际用量为 2.5 g，仅补扣差额 1.0 g
        r3 = inventory.consume(self.st, 1, 2.5, "g", deduct_key="component:9", note="修改用量")
        self.assertAlmostEqual(r3["deducted"], 1.0)
        self.assertAlmostEqual(r3["remaining"], 17.5)
        # 跨维度（mL vs g）只留流水不扣减
        r4 = inventory.consume(self.st, 1, 5.0, "mL", note="跨维度")
        self.assertIsNone(r4["deducted"])
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM stock_consumption").fetchone()[0], 4)

    def test_inventory_caps_deduction_and_reverses_without_over_refund(self):
        self.conn.execute("UPDATE samples SET amount=5.0 WHERE id=1")
        self.conn.commit()
        # 库存只有 5g，目标 8g：只能真的扣 5g（不能记 deducted=8）
        r1 = inventory.consume(self.st, 1, 8.0, "g", deduct_key="cap:1")
        self.assertEqual(r1["deducted"], 5.0)
        self.assertEqual(r1["remaining"], 0.0)
        # 把目标从 8 调到 2：已经实扣 5，因此只回补 3 → 3g
        r2 = inventory.consume(self.st, 1, 2.0, "g", deduct_key="cap:1")
        self.assertEqual(r2["deducted"], -3.0)
        self.assertAlmostEqual(r2["remaining"], 3.0)
        self.assertLessEqual(self.conn.execute(
            "SELECT amount FROM samples WHERE id=1").fetchone()[0], 5.0)
        # 清空 actual → 目标 0：回补剩余 2 → 5g，不能超过初始库存
        r3 = inventory.consume(self.st, 1, 0, "g", deduct_key="cap:1")
        self.assertAlmostEqual(r3["remaining"], 5.0)
        # 不带 deduct_key 的手动登记 0 仍是非法的
        self.assertFalse(inventory.consume(self.st, 1, 0, "g")["ok"])

    def test_inventory_alerts_and_location(self):
        a = inventory.alerts(self.conn, days=30)
        self.assertEqual(len(a["expiring"]), 1)
        self.assertEqual(a["expiring"][0]["days_left"], 10)
        self.assertEqual(inventory.location_parts("冷藏A/2层/盒03/A1"),
                         ["冷藏A", "2层", "盒03", "A1"])
        self.conn.execute("UPDATE samples SET amount=2.0")
        a2 = inventory.alerts(self.conn)
        self.assertEqual(len(a2["low_stock"]), 1)
        self.conn.execute("UPDATE samples SET amount=0")
        a3 = inventory.alerts(self.conn)
        self.assertEqual(len(a3["empty"]), 1)

    def test_barcode_payload_parse_and_svg(self):
        q = barcode.payload("sample", 1, "ISAKRJDGNUQOIC-UHFFFAOYSA-N")
        self.assertEqual(q, "ELN2:S:1:ISAKRJDGNUQOIC")
        for text, kind, oid in ((q, "sample", 1), ("ELN2-S-1", "sample", 1),
                                ("ELN2:R:25", "reaction", 25), ("42", "sample", 42)):
            got = barcode.parse_code(text)
            self.assertTrue(got["ok"])
            self.assertEqual((got["kind"], got["id"]), (kind, oid))
        self.assertFalse(barcode.parse_code("not-a-code")["ok"])
        # 可读文本二维码：含名称、关键信息、短码，且可从中提取定位
        txt = barcode.text_from_record(
            {"id": 1, "name": "尿嘧啶", "formula": "C4H4N2O2", "mw": 112.09,
             "amount": 20, "unit": "g", "location_path": "冷藏A/2层/盒03/A1"})
        self.assertIn("药剂：尿嘧啶", txt)
        self.assertIn("C4H4N2O2", txt)
        self.assertIn("存量 20g", txt)
        self.assertIn("ELN2-S-1", txt)
        got = barcode.parse_code(txt)
        self.assertTrue(got["ok"])
        self.assertEqual((got["kind"], got["id"]), ("sample", 1))
        rtxt = barcode.text_from_record(
            {"id": 25, "title": "盐酸羟胺", "code": "7-62", "yield_pct": 85.0}, "reaction")
        self.assertIn("反应：7-62 盐酸羟胺", rtxt)
        self.assertIn("产率 85%", rtxt)
        self.assertEqual(barcode.parse_code(rtxt)["id"], 25)
        svg = barcode.qr_svg("sample", 1, size=300, text=txt)
        self.assertIn("<svg", svg)
        self.assertIn("<rect", svg)

    def test_rfc3161_build_and_verify(self):
        from cryptography import x509
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import padding, rsa
        from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

        digest = hashlib.sha256(b"eln2 content").hexdigest()
        req = rfc3161.build_request(digest)
        self.assertEqual(rfc3161._parse(req)[0], 0x30)
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Test TSA")])
        now = datetime.datetime.now(datetime.timezone.utc)
        cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name)
                .public_key(key.public_key()).serial_number(1)
                .not_valid_before(now - datetime.timedelta(days=1))
                .not_valid_after(now + datetime.timedelta(days=1))
                .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.TIME_STAMPING]),
                               critical=True)
                .sign(key, hashes.SHA256()))
        alg = rfc3161._seq(rfc3161._oid(rfc3161.OID_SHA256), rfc3161._tlv(0x05, b""))
        imprint = rfc3161._seq(alg, rfc3161._octet(bytes.fromhex(digest)))
        gen = now.strftime("%Y%m%d%H%M%SZ")
        tst = rfc3161._seq(rfc3161._int(1), rfc3161._oid("1.2.3.4"), imprint,
                           rfc3161._int(7), rfc3161._tlv(0x17, gen.encode()))
        md = rfc3161._seq(rfc3161._oid(rfc3161.OID_MESSAGE_DIGEST),
                          rfc3161._set(rfc3161._octet(hashlib.sha256(tst).digest())))
        ct_attr = rfc3161._seq(rfc3161._oid(rfc3161.OID_CONTENT_TYPE),
                               rfc3161._set(rfc3161._oid(rfc3161.OID_TST_INFO)))
        signed_attrs = md + ct_attr
        sig = key.sign(rfc3161._tlv(0x31, signed_attrs), padding.PKCS1v15(), hashes.SHA256())
        si = rfc3161._seq(rfc3161._int(1), rfc3161._seq(rfc3161._tlv(0x04, b"1234"), alg),
                          rfc3161._tlv(0xA0, signed_attrs), alg, rfc3161._octet(sig))
        sd = rfc3161._seq(rfc3161._int(3), rfc3161._set(alg),
                          rfc3161._seq(rfc3161._oid(rfc3161.OID_TST_INFO),
                                       rfc3161._tlv(0xA0, rfc3161._octet(tst))),
                          rfc3161._tlv(0xA0, cert.public_bytes(serialization.Encoding.DER)),
                          rfc3161._set(si))
        token = rfc3161._seq(rfc3161._oid(rfc3161.OID_SIGNED_DATA), rfc3161._tlv(0xA0, sd))
        # 自带的自签名证书默认不受系统信任：必须拒绝
        untrusted = rfc3161.verify_timestamp(token, digest)
        self.assertFalse(untrusted["ok"])
        # 显式信任该测试证书后才通过（模拟部署把 TSA 根证书放入信任库）
        good = rfc3161.verify_timestamp(token, digest, trusted_roots=[cert])
        self.assertTrue(good["ok"], good)
        self.assertEqual(good["gen_time"], gen)
        bad = rfc3161.verify_timestamp(token, hashlib.sha256(b"other").hexdigest(),
                                       trusted_roots=[cert])
        self.assertFalse(bad["ok"])
        # 地址策略：本机/内网/非 http(s) 均拒绝
        self.assertFalse(rfc3161.validate_tsa_url("http://127.0.0.1:8765/tsa")[0])
        self.assertFalse(rfc3161.validate_tsa_url("file:///etc/passwd")[0])


if __name__ == "__main__":
    unittest.main()
