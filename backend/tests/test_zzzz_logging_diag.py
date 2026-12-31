# -*- coding: utf-8 -*-
"""日志脱敏/轮转、日志与审计 HTTP 入口移除、本机只读诊断 CLI 回归。"""
from __future__ import annotations

import importlib.util
import json
import logging
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TOOL = ROOT / "tools" / "eln_diag.py"
if str(ROOT / "backend") not in sys.path:
    sys.path.insert(0, str(ROOT / "backend"))

# 单独运行本文件时也要先隔离，避免 app.auth 的模块级路径读到真实 data/。
if not os.environ.get("ELN_DB"):
    _TMP_ENV = Path(tempfile.mkdtemp(prefix="eln2-diagtest-"))
    os.environ["ELN_DATA"] = str(_TMP_ENV / "data")
    os.environ["ELN_DB"] = str(_TMP_ENV / "data" / "eln.db")
    os.environ["ELN_AUTH"] = "0"

from app import audit as audit_mod  # noqa: E402
from app.log_redact import (RedactingFilter, RedactingFormatter,  # noqa: E402
                            redact_sensitive)


def _load_cli():
    spec = importlib.util.spec_from_file_location("eln_diag", TOOL)
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(mod)
    return mod


diag = _load_cli()


def _clean_env() -> dict:
    env = {k: v for k, v in os.environ.items() if k not in ("ELN_DB", "ELN_DATA", "ELN_AUTH")}
    env["PYTHONIOENCODING"] = "utf-8"
    return env


def _run_cli(*args: str, env: dict | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(TOOL), *args],
        capture_output=True, text=True, encoding="utf-8",
        env=env or _clean_env(), cwd=str(ROOT), timeout=60,
    )


def _make_audit_db(path: Path, entries: list[tuple[str, str, str, str]]) -> None:
    """用生产 audit.append 造数据，确保哈希链/锚点与真实库一致。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(path)
    con.row_factory = sqlite3.Row
    try:
        con.executescript(
            "CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);"
            "CREATE TABLE audit_log ("
            " id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT NOT NULL, actor TEXT NOT NULL,"
            " action TEXT NOT NULL, kind TEXT, oid INTEGER, summary TEXT, before TEXT,"
            " after TEXT, prev_hash TEXT, hash TEXT NOT NULL);")
        for actor, action, kind, summary in entries:
            audit_mod.append(con, action, kind, 1, summary, {"k": "v"}, actor=actor)
        con.commit()
    finally:
        con.close()


def _snapshot(path: Path) -> tuple[int, str]:
    import hashlib
    return path.stat().st_mtime_ns, hashlib.sha256(path.read_bytes()).hexdigest()


class RedactionTests(unittest.TestCase):
    def test_sensitive_patterns_are_masked(self):
        raw = (
            "GET /api/attachment/1?ticket=TICKET123&x=1 HTTP/1.1\n"
            "Authorization: Bearer BEARER123\n"
            "Cookie: eln_sid=COOKIE123; other=1\n"
            "Set-Cookie: eln_sid=SETCOOKIE123\n"
            "password=PASS123\n"
            "password='SINGLE123' ticket=\"DOUBLE456\" token='TOK789'\n"
            '{"password":"JSONPASS","ticket":"JSONTICKET","safe":"keep"}\n'
            "{'Authorization': 'Bearer DICTOKEN', 'cookie': 'DICTCOOKIE'}\n"
            "plain request 200 x=1\n"
        )
        out = redact_sensitive(raw)
        for secret in ("TICKET123", "BEARER123", "COOKIE123", "SETCOOKIE123",
                       "PASS123", "SINGLE123", "DOUBLE456", "TOK789",
                       "JSONPASS", "JSONTICKET", "DICTOKEN", "DICTCOOKIE"):
            self.assertNotIn(secret, out, f"未脱敏：{secret}\n{out}")
        self.assertIn("x=1", out)
        self.assertIn("keep", out)
        self.assertIn("plain request 200", out)

    def test_formatter_masks_message_and_traceback(self):
        try:
            raise ValueError("failed at /print/x?ticket=TB123")
        except ValueError:
            exc_info = sys.exc_info()
        rec = logging.LogRecord("eln2", logging.ERROR, __file__, 1,
                                "request ?ticket=MSG123", (), exc_info)
        out = RedactingFormatter("%(message)s").format(rec)
        self.assertNotIn("MSG123", out)
        self.assertNotIn("TB123", out)

    def test_filter_masks_third_party_access_args(self):
        flt = RedactingFilter()
        rec = logging.LogRecord("uvicorn.access", logging.INFO, __file__, 1,
                                '%s - "%s %s HTTP/%s" %d',
                                ("127.0.0.1:1", "GET", "/api/attachment/1?ticket=ACC123", "1.1", 200),
                                None)
        self.assertTrue(flt.filter(rec))
        self.assertNotIn("ACC123", str(rec.args))
        self.assertNotIn("ACC123", rec.getMessage())

    def test_logging_setup_redacts_and_rotates_in_isolated_process(self):
        tmp = Path(tempfile.mkdtemp(prefix="eln2-logtest-"))
        try:
            data = tmp / "data"
            script = (
                "import sys\n"
                f"sys.path.insert(0, {str(ROOT / 'backend')!r})\n"
                "from app import logging_setup as ls\n"
                "lg = ls.setup()\n"
                "for i in range(260):\n"
                "    lg.info('noise %d ticket=%s password=%s', i, 'SECRET%d' % i, 'PASS%d' % i)\n"
                "ls.append_ui_line('ua ticket=UASECRET password=UAPASS')\n"
            )
            env = _clean_env()
            env["ELN_DATA"] = str(data)
            env["ELN_LOG_MAX_BYTES"] = "10000"
            env["ELN_LOG_BACKUPS"] = "2"
            r = subprocess.run([sys.executable, "-c", script], capture_output=True,
                               text=True, encoding="utf-8", env=env, cwd=str(ROOT), timeout=60)
            self.assertEqual(r.returncode, 0, r.stderr)
            logs = sorted(data.glob("app.log*"))
            self.assertGreaterEqual(len(logs), 2, f"未触发滚动：{[p.name for p in logs]}")
            for p in logs:
                text = p.read_text("utf-8")
                self.assertNotIn("SECRET", text)
                self.assertNotIn("PASS", text)
            self.assertIn("***", (data / "app.log").read_text("utf-8"))
            ui = (data / "ui.log").read_text("utf-8")
            self.assertNotIn("UASECRET", ui)
            self.assertNotIn("UAPASS", ui)
            self.assertIn("***", ui)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class AuditHttpRemovalTests(unittest.TestCase):
    def test_log_and_audit_routes_are_removed(self):
        from app.main import app
        paths = {getattr(r, "path", "") for r in app.routes}
        for path in ("/api/logs", "/api/logs/open-folder", "/api/audit", "/api/audit/verify"):
            self.assertNotIn(path, paths, f"HTTP 路由仍存在：{path}")


class DiagCliTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="eln2-cli-"))
        self.data = self.tmp / "data"
        self.data.mkdir(parents=True)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _logs_fixture(self) -> None:
        (self.data / "app.log.1").write_text("backup-1\nbackup-2\n", "utf-8")
        (self.data / "app.log").write_text(
            "new-1 https://127.0.0.1/api/attachment/1?ticket=TICKET123&x=1\n"
            "new-2 password=TOPSECRET\n", "utf-8")
        (self.data / "ui.log").write_text("ui-heartbeat ticket=UITICKET\n", "utf-8")

    def test_logs_tail_merges_rotations_and_redacts(self):
        self._logs_fixture()
        before = {p.name: _snapshot(p) for p in self.data.iterdir()}
        r = _run_cli("--data-dir", str(self.data), "logs", "tail", "app", "--lines", "3")
        self.assertEqual(r.returncode, 0, r.stderr)
        lines = r.stdout.splitlines()
        self.assertEqual(len(lines), 3, lines)
        self.assertEqual(lines[0], "backup-2")
        self.assertIn("ticket=***", lines[1])
        self.assertIn("password=***", lines[2])
        self.assertNotIn("TICKET123", r.stdout)
        self.assertNotIn("TOPSECRET", r.stdout)
        j = _run_cli("logs", "tail", "--name", "app", "--lines", "3", "--json",
                     "--data-dir", str(self.data))
        self.assertEqual(j.returncode, 0, j.stderr)
        payload = json.loads(j.stdout)
        self.assertEqual(payload["count"], 3)
        self.assertEqual(payload["files"], ["app.log", "app.log.1"])
        after = {p.name: _snapshot(p) for p in self.data.iterdir()}
        self.assertEqual(before, after, "CLI 读取日志不应改动文件")

    def test_logs_bundle_contains_redacted_logs_and_manifest(self):
        self._logs_fixture()
        out = self.tmp / "logs.zip"
        r = _run_cli("--data-dir", str(self.data), "logs", "bundle", "--output", str(out))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(out.is_file())
        with zipfile.ZipFile(out) as zf:
            names = set(zf.namelist())
            self.assertIn("logs/app.log", names)
            self.assertIn("logs/app.log.1", names)
            self.assertIn("logs/ui.log", names)
            self.assertIn("manifest.json", names)
            for name in names:
                data = zf.read(name)
                self.assertNotIn(b"TICKET123", data)
                self.assertNotIn(b"TOPSECRET", data)
                self.assertNotIn(b"UITICKET", data)
            manifest = json.loads(zf.read("manifest.json"))
            self.assertTrue(manifest["redacted"])
            self.assertEqual(len(manifest["files"]), 3)
        # 默认拒绝覆盖
        r2 = _run_cli("--data-dir", str(self.data), "logs", "bundle", "--output", str(out))
        self.assertNotEqual(r2.returncode, 0)
        self.assertIn("已存在", r2.stderr)
        r3 = _run_cli("--data-dir", str(self.data), "logs", "bundle", "--output", str(out),
                      "--force")
        self.assertEqual(r3.returncode, 0, r3.stderr)

    def test_audit_tail_verify_export_and_readonly(self):
        _make_audit_db(self.data / "eln.db", [
            ("admin", "create", "sample", "新建药剂"),
            ("admin", "consume", "sample", "消耗 2.5 g"),
            ("alice", "delete", "reaction", "删除反应"),
        ])
        db = self.data / "eln.db"
        before = _snapshot(db)
        # verify 与生产 audit.verify 结果一致
        r = _run_cli("--data-dir", str(self.data), "audit", "verify", "--json")
        self.assertEqual(r.returncode, 0, r.stderr)
        result = json.loads(r.stdout)
        self.assertTrue(result["ok"])
        self.assertEqual(result["count"], 3)
        self.assertTrue(result["anchored"])
        self.assertEqual(result["db"], str(db.resolve()))
        con = sqlite3.connect(db)
        con.row_factory = sqlite3.Row
        try:
            self.assertEqual(diag._audit_verify(con), audit_mod.verify(con))
            ts = con.execute("SELECT ts FROM audit_log ORDER BY id LIMIT 1").fetchone()[0]
        finally:
            con.close()
        day = ts[:10]
        r = _run_cli("--data-dir", str(self.data), "audit", "tail", "--limit", "2", "--json")
        self.assertEqual(r.returncode, 0, r.stderr)
        items = json.loads(r.stdout)["items"]
        self.assertEqual([x["id"] for x in items], [3, 2])
        r = _run_cli("--data-dir", str(self.data), "audit", "tail", "--action", "consume",
                     "--json")
        self.assertEqual([x["oid"] for x in json.loads(r.stdout)["items"]], [1])
        r = _run_cli("--data-dir", str(self.data), "audit", "tail", "--actor", "alice",
                     "--json")
        self.assertEqual([x["action"] for x in json.loads(r.stdout)["items"]], ["delete"])
        # JSON 导出含 verify；按日期过滤；CSV 导出列齐全
        r = _run_cli("--data-dir", str(self.data), "audit", "export",
                     "--format", "json", "--since", day, "--until", day)
        self.assertEqual(r.returncode, 0, r.stderr)
        exported = json.loads(r.stdout)
        self.assertEqual(exported["count"], 3)
        self.assertTrue(exported["verify"]["ok"])
        self.assertEqual(exported["schema"], "eln2-audit-export/1")
        r = _run_cli("--data-dir", str(self.data), "audit", "export",
                     "--format", "csv", "--output", str(self.tmp / "audit.csv"))
        self.assertEqual(r.returncode, 0, r.stderr)
        csv_text = (self.tmp / "audit.csv").read_text("utf-8")
        self.assertTrue(csv_text.startswith("id,ts,actor,action,kind,oid,summary,"))
        self.assertEqual(len(csv_text.strip().splitlines()), 4)
        r = _run_cli("--data-dir", str(self.data), "audit", "export",
                     "--format", "json", "--since", "2099-01-01")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout)["count"], 0)
        # 只读：文件 mtime/哈希未变
        self.assertEqual(before, _snapshot(db), "CLI 审计读取不应改动数据库")

    def test_audit_verify_detects_tamper_and_tail_delete(self):
        src = self.data / "eln.db"
        _make_audit_db(src, [
            ("admin", "create", "sample", "一"),
            ("admin", "update", "sample", "二"),
            ("admin", "delete", "sample", "三"),
        ])
        # 篡改中间行
        tampered = self.data / "tampered.db"
        shutil.copy2(src, tampered)
        con = sqlite3.connect(tampered)
        con.execute("UPDATE audit_log SET summary='改过' WHERE id=2")
        con.commit()
        con.close()
        r = _run_cli("--db", str(tampered), "audit", "verify", "--json")
        self.assertEqual(r.returncode, 1)
        res = json.loads(r.stdout)
        self.assertFalse(res["ok"])
        self.assertEqual(res["broken_at"], 2)
        # 删除尾部行：链仍自洽，但锚点应检出
        tail = self.data / "tail.db"
        shutil.copy2(src, tail)
        con = sqlite3.connect(tail)
        con.execute("DELETE FROM audit_log WHERE id=3")
        con.commit()
        con.close()
        r = _run_cli("--db", str(tail), "audit", "verify", "--json")
        self.assertEqual(r.returncode, 1)
        self.assertFalse(json.loads(r.stdout)["ok"])
        # 导出损坏库：仍写出文件，但退出码非 0 且有警告
        r = _run_cli("--db", str(tampered), "audit", "export", "--format", "json",
                     "--output", str(self.tmp / "bad.json"))
        self.assertEqual(r.returncode, 1)
        self.assertIn("校验未通过", r.stderr)
        self.assertTrue((self.tmp / "bad.json").is_file())

    def test_uid_resolution_and_bundle(self):
        _make_audit_db(self.data / "eln.db", [("admin", "create", "sample", "管理员库")])
        _make_audit_db(self.data / "users" / "u_sub" / "eln.db",
                       [("sub", "create", "sample", "子账户库")])
        (self.data / "accounts.json").write_text(json.dumps({"users": [
            {"id": "u_admin", "name": "admin", "data_dir": ""},
            {"id": "u_sub", "name": "sub", "data_dir": "users/u_sub"},
        ]}, ensure_ascii=False), "utf-8")
        r = _run_cli("--data-dir", str(self.data), "--uid", "u_sub", "audit", "tail", "--json")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout)["items"][0]["actor"], "sub")
        r = _run_cli("audit", "tail", "--json", "--data-dir", str(self.data),
                     "--uid", "u_admin")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout)["items"][0]["actor"], "admin")
        r = _run_cli("--data-dir", str(self.data), "--uid", "nobody", "audit", "verify")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("未找到账户", r.stderr)
        # 日志 + 审计综合包
        (self.data / "app.log").write_text("hello ticket=BTICKET\n", "utf-8")
        out = self.tmp / "diag.zip"
        r = _run_cli("--data-dir", str(self.data), "bundle", "--output", str(out))
        self.assertEqual(r.returncode, 0, r.stderr)
        with zipfile.ZipFile(out) as zf:
            names = set(zf.namelist())
            for name in ("logs/app.log", "audit/audit.json", "audit/audit.csv", "manifest.json"):
                self.assertIn(name, names)
            self.assertNotIn(b"BTICKET", zf.read("logs/app.log"))
            manifest = json.loads(zf.read("manifest.json"))
            self.assertTrue(manifest["audit"]["included"])
            self.assertTrue(manifest["audit"]["verify"]["ok"])
            self.assertEqual(manifest["audit"]["count"], 1)

    def test_logs_reject_db_options(self):
        r = _run_cli("--db", str(self.tmp / "x.db"), "logs", "tail", "app")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("不接受 --db", r.stderr)


if __name__ == "__main__":
    unittest.main()
