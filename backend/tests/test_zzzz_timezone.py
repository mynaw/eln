# -*- coding: utf-8 -*-
"""时区支持回归：带偏移 ISO 存储、旧格式兼容、目标时区换算与日历分组。

沿用 test_security 建立的临时库/临时 ELN_DATA，不碰生产库。
"""
from __future__ import annotations

import os
import shutil
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
# 单独运行本文件时自建独立临时库；discover 模式下 test_security 已设置 ELN_DB。
# 绝不碰生产库 data/eln.db。
if not os.environ.get("ELN_DB"):
    TMP = Path(tempfile.mkdtemp(prefix="eln2-tz-"))
    from _eln_tmp import track_temp as _track_temp
    _track_temp(TMP)
    os.environ["ELN_DATA"] = str(TMP / "data")
    os.environ["ELN_DB"] = str(TMP / "data" / "eln.db")
    os.environ["ELN_AUTH"] = "0"
    if str(ROOT / "backend") not in sys.path:
        sys.path.insert(0, str(ROOT / "backend"))

from fastapi.testclient import TestClient  # noqa: E402

from app.main import app
from app.service import open_store, src_import

schema = src_import("store_schema")


class TimeZoneUtilTests(unittest.TestCase):
    def test_now_has_offset(self):
        s = schema.now()
        self.assertRegex(s, r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}[+-]\d{2}:\d{2}$")
        dt = schema.parse_ts(s)
        self.assertIsNotNone(dt)
        self.assertIsNotNone(dt.tzinfo)
        # 与真实时刻相差不超过 1 分钟
        self.assertLess(abs((datetime.now().astimezone() - dt).total_seconds()), 90)

    def test_parse_legacy_formats(self):
        a = schema.parse_ts("2026-11-19 10:51")
        b = schema.parse_ts("2026-11-19 10:51:07")
        self.assertIsNotNone(a)
        self.assertIsNotNone(b)
        self.assertEqual(a.strftime("%Y-%m-%d %H:%M"), "2026-11-19 10:51")
        self.assertEqual(b.strftime("%Y-%m-%d %H:%M:%S"), "2026-11-19 10:51:07")
        self.assertIsNone(schema.parse_ts(""))
        self.assertIsNone(schema.parse_ts("not-a-time"))

    def test_fmt_ts_converts_timezones(self):
        src = "2026-12-27T06:00+00:00"
        self.assertEqual(schema.fmt_ts(src, "UTC"), "2026-12-27 06:00")
        self.assertEqual(schema.fmt_ts(src, "Asia/Shanghai"), "2026-12-27 14:00")
        self.assertEqual(schema.fmt_ts(src, "America/New_York"), "2026-12-27 01:00")
        # 跨日换算
        self.assertEqual(schema.fmt_ts("2026-12-27T20:00+00:00", "Asia/Shanghai"),
                         "2026-12-28 04:00")
        # 非法时区名安全退回本机，不抛异常
        self.assertRegex(schema.fmt_ts(src, "Invalid/Zone"), r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}$")
        self.assertEqual(schema.fmt_ts(""), "")


class TimeZoneCalendarTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = TestClient(app)

    def test_calendar_groups_by_requested_timezone(self):
        # 同一时刻 2026-12-27T18:00Z：北京 12-28 02:00，纽约 12-27 13:00
        with open_store() as (st, _):
            cur = st.conn.execute(
                "INSERT INTO samples(name, created, updated) VALUES (?,?,?)",
                ("__tz_probe__", "2026-12-27T18:00+00:00", "2026-12-27T18:00+00:00"),
            )
            sid = cur.lastrowid
            st.conn.commit()
        try:
            def probe(events: dict, day: str) -> list[dict]:
                return [e for e in events.get(day, []) if e["title"] == "__tz_probe__"]

            r_sh = self.client.get("/api/calendar", params={"year": 2026, "month": 12,
                                                            "tz": "Asia/Shanghai"})
            self.assertEqual(r_sh.status_code, 200)
            hits = probe(r_sh.json()["events"], "2026-12-28")
            self.assertEqual(len(hits), 1)
            self.assertEqual(hits[0]["time"], "02:00")

            r_ny = self.client.get("/api/calendar", params={"year": 2026, "month": 12,
                                                            "tz": "America/New_York"})
            self.assertEqual(r_ny.status_code, 200)
            hits = probe(r_ny.json()["events"], "2026-12-27")
            self.assertEqual(len(hits), 1)
            self.assertEqual(hits[0]["time"], "13:00")

            bad = self.client.get("/api/calendar", params={"year": 2026, "month": 12,
                                                           "tz": "Invalid/Zone"})
            self.assertEqual(bad.status_code, 400)
        finally:
            with open_store() as (st, _):
                st.conn.execute("DELETE FROM samples WHERE id=?", (sid,))
                st.conn.commit()


if __name__ == "__main__":
    unittest.main()
