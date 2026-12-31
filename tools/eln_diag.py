#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""ELN 本机只读诊断/审计工具（不占程序界面，不连接网络）。

用途：
  * 排查问题：看日志尾部、打包日志（自动脱敏）供远程支持；
  * 审计追踪：查询审计记录、校验 SHA-256 哈希链与锚点、导出 JSON/CSV 做外部归档。

本工具只读取日志/data 目录和 SQLite（`mode=ro`），不会启动 Web 服务、不会写业务表。
（WAL 模式下 SQLite 为读取实时 -wal 内容，可能创建/更新 -wal/-shm 协调文件。）
界面不提供日志/审计入口；这是运维/管理员的本机读取方式。

示例：
  python tools\\eln_diag.py logs tail app --lines 200
  python tools\\eln_diag.py logs bundle --output D:\\support\\logs.zip
  python tools\\eln_diag.py audit tail --limit 100
  python tools\\eln_diag.py audit verify
  python tools\\eln_diag.py audit export --since 2026-12-01 --format csv --output audit.csv
  python tools\\eln_diag.py --data-dir D:\\ELN\\data --uid u_12345678 audit verify
  python tools\\eln_diag.py bundle --output D:\\support\\diag.zip

全局选项可写在子命令前或后：--data-dir 数据目录（默认 ELN_DATA 或项目 data）；
审计子命令另可用 --db 指定库、--uid 按 accounts.json 定位账户库（二者互斥）。
`--uid` 对首个管理员（data_dir=""）默认使用 <data-dir>/eln.db；如服务启动时用
ELN_DB 指向别处，请改用 --db。
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import os
import re
import sqlite3
import sys
import tempfile
import zipfile
from datetime import date, datetime, time as dtime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
_BACKEND = ROOT / "backend"
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))

try:
    from app.log_redact import redact_sensitive
except Exception as exc:  # pragma: no cover - 仓库不完整时给出可读错误
    print(f"错误：无法加载日志脱敏模块（请从完整项目运行本工具）：{exc}", file=sys.stderr)
    raise SystemExit(1)

LOG_BASES = ("app", "ui", "fatal")
DEFAULT_LINES = 200
MAX_LINES = 5000
MAX_AUDIT_LIMIT = 2000
AUDIT_FIELDS = ("id", "ts", "actor", "action", "kind", "oid", "summary",
                "before", "after", "prev_hash", "hash")
CSV_FIELDS = AUDIT_FIELDS


class CliError(Exception):
    """可预期的输入/读取错误：只打印中文说明，不打印堆栈。"""


def _now_utc() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _now_stamp() -> str:
    return datetime.now().strftime("%Y%m%d-%H%M%S")


def _print_json(obj: Any) -> None:
    sys.stdout.write(json.dumps(obj, ensure_ascii=False, indent=2) + "\n")


def _data_dir(args: argparse.Namespace) -> Path:
    raw = getattr(args, "data_dir", None) or os.environ.get("ELN_DATA") or (ROOT / "data")
    return Path(raw).expanduser().resolve()


def _explicit_data_dir(args: argparse.Namespace) -> bool:
    return bool(getattr(args, "data_dir", None))


def _resolve_uid_db(args: argparse.Namespace, data_dir: Path) -> Path:
    uid = str(args.uid)
    accounts = data_dir / "accounts.json"
    if not accounts.is_file():
        raise CliError(f"未找到账户文件：{accounts}（--uid 只适用于账户模式数据目录）")
    try:
        data = json.loads(accounts.read_text("utf-8"))
    except (OSError, ValueError) as exc:
        raise CliError(f"读取账户文件失败：{accounts}（{exc}）") from exc
    users = data.get("users") if isinstance(data, dict) else None
    if not isinstance(users, list):
        raise CliError(f"账户文件格式异常：{accounts}")
    for u in users:
        if isinstance(u, dict) and str(u.get("id")) == uid:
            rel = u.get("data_dir", "")
            if rel == "":
                # 首个管理员沿用旧库；仅当没有显式 --data-dir 时才跟随 ELN_DB。
                env_db = os.environ.get("ELN_DB")
                if env_db and not _explicit_data_dir(args):
                    return Path(env_db).expanduser().resolve()
                return (data_dir / "eln.db").resolve()
            return (data_dir / str(rel) / "eln.db").resolve()
    ids = ", ".join(str(u.get("id")) for u in users if isinstance(u, dict)) or "（无）"
    raise CliError(f"未找到账户 id={uid}；accounts.json 中的 id：{ids}")


def _audit_db(args: argparse.Namespace, data_dir: Path) -> Path:
    if getattr(args, "db", None) and getattr(args, "uid", None):
        raise CliError("--db 与 --uid 不能同时使用")
    if getattr(args, "db", None):
        path = Path(args.db).expanduser().resolve()
    elif getattr(args, "uid", None):
        path = _resolve_uid_db(args, data_dir)
    else:
        env_db = os.environ.get("ELN_DB")
        if env_db and not _explicit_data_dir(args):
            path = Path(env_db).expanduser().resolve()
        else:
            path = (data_dir / "eln.db").resolve()
    if not path.is_file():
        raise CliError(f"数据库不存在：{path}")
    return path


def _open_audit(path: Path) -> sqlite3.Connection:
    """只读打开审计库；绝不创建/修改数据库文件。"""
    uri = path.as_uri() + "?mode=ro"
    try:
        conn = sqlite3.connect(uri, uri=True, timeout=10)
    except sqlite3.Error as exc:
        raise CliError(f"无法只读打开数据库：{path}（{exc}）") from exc
    conn.row_factory = sqlite3.Row
    try:
        has = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='audit_log'").fetchone()
    except sqlite3.Error as exc:
        conn.close()
        raise CliError(f"读取数据库结构失败：{path}（{exc}）") from exc
    if not has:
        conn.close()
        raise CliError(f"该库没有 audit_log 表，不是 ELN 审计库：{path}")
    return conn


def _audit_filter_sql(args: argparse.Namespace) -> tuple[str, list[Any]]:
    where: list[str] = []
    params: list[Any] = []
    for key in ("action", "kind", "actor"):
        val = getattr(args, key, None)
        if val:
            where.append(f"{key}=?")
            params.append(val)
    since = getattr(args, "since", None)
    until = getattr(args, "until", None)
    if since:
        where.append("ts>=?")
        params.append(_norm_time(since, end=False))
    if until:
        where.append("ts<=?")
        params.append(_norm_time(until, end=True))
    if since and until and params[-2] > params[-1]:
        raise CliError("--since 不能晚于 --until")
    return (" WHERE " + " AND ".join(where)) if where else "", params


def _norm_time(value: str, *, end: bool) -> str:
    s = (value or "").strip()
    try:
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", s):
            d = date.fromisoformat(s)
            dt = datetime.combine(d, dtime.max if end else dtime.min, tzinfo=timezone.utc)
        else:
            txt = s[:-1] + "+00:00" if s.endswith(("Z", "z")) else s
            dt = datetime.fromisoformat(txt)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            dt = dt.astimezone(timezone.utc)
    except ValueError as exc:
        raise CliError(f"时间格式无法识别：{value}（使用 YYYY-MM-DD 或 ISO 8601）") from exc
    return dt.strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def _audit_rows(conn: sqlite3.Connection, where: str, params: list[Any],
                *, limit: int | None = None, newest_first: bool = False) -> list[dict]:
    order = "DESC" if newest_first else "ASC"
    sql = "SELECT * FROM audit_log" + where + f" ORDER BY id {order}"
    if limit is not None:
        sql += " LIMIT ?"
        params = [*params, int(limit)]
    try:
        rows = conn.execute(sql, tuple(params)).fetchall()
    except sqlite3.Error as exc:
        raise CliError(f"查询审计记录失败：{exc}") from exc
    return [dict(r) for r in rows]


# ---- 与 backend/app/audit.py 的 verify/_calc 算法保持一致（变更时请同步并跑回归） ----
def _audit_calc(ts: str, actor: str, action: str, kind: str | None, oid: int | None,
                summary: str, before: str | None, after: str | None,
                prev_hash: str | None) -> str:
    raw = "|".join("" if x is None else str(x) for x in (
        ts, actor, action, kind or "", oid if oid is not None else "",
        summary, before or "", after or "", prev_hash or ""))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _audit_verify(conn: sqlite3.Connection) -> dict:
    try:
        rows = conn.execute(
            "SELECT id, ts, actor, action, kind, oid, summary, before, after, prev_hash, hash "
            "FROM audit_log ORDER BY id").fetchall()
    except sqlite3.Error as exc:
        raise CliError(f"读取审计链失败：{exc}") from exc
    prev = None
    broken_at = None
    for r in rows:
        want = _audit_calc(r["ts"], r["actor"], r["action"], r["kind"], r["oid"],
                           r["summary"] or "", r["before"], r["after"], r["prev_hash"])
        if r["prev_hash"] != prev or want != r["hash"]:
            broken_at = r["id"]
            break
        prev = r["hash"]
    anchor = None
    try:
        row = conn.execute("SELECT value FROM meta WHERE key=?", ("audit_anchor",)).fetchone()
        if row:
            anchor = json.loads(row[0])
    except (sqlite3.Error, ValueError, TypeError):
        anchor = None
    if not isinstance(anchor, dict):
        anchor = None
    if broken_at is None and anchor is not None:
        last = rows[-1] if rows else None
        head_matches = (
            (last["id"] if last else None) == anchor.get("id")
            and (last["hash"] if last else None) == anchor.get("hash")
            and len(rows) == anchor.get("count")
        )
        if not head_matches:
            broken_at = anchor.get("id")
            if broken_at is None and rows:
                broken_at = rows[-1]["id"]
    return {"ok": broken_at is None, "count": len(rows), "broken_at": broken_at,
            "anchored": anchor is not None}


def _log_file_list(data_dir: Path, only: str | None = None) -> list[Path]:
    """列出已知日志及轮转备份，新的在前：app.log, app.log.1, app.log.2, ..."""
    if not data_dir.is_dir():
        raise CliError(f"数据目录不存在：{data_dir}")
    names = (only,) if only else LOG_BASES
    out: list[Path] = []
    try:
        entries = list(data_dir.iterdir())
    except OSError as exc:
        raise CliError(f"读取数据目录失败：{data_dir}（{exc}）") from exc
    for name in names:
        base = data_dir / f"{name}.log"
        if base.is_file():
            out.append(base)
        backup_re = re.compile(rf"^{re.escape(name)}\.log\.(\d+)$")
        backups: list[tuple[int, Path]] = []
        for p in entries:
            m = backup_re.match(p.name)
            if m and p.is_file():
                backups.append((int(m.group(1)), p))
        backups.sort(key=lambda x: x[0])
        out.extend(p for _, p in backups)
    return out


def _read_log_redacted(path: Path) -> str:
    try:
        raw = path.read_bytes().decode("utf-8", "replace")
    except OSError as exc:
        raise CliError(f"读取日志失败：{path}（{exc}）") from exc
    return redact_sensitive(raw)


def _tail_logs(data_dir: Path, name: str, count: int) -> tuple[list[str], list[Path]]:
    files = _log_file_list(data_dir, name)
    if not files:
        raise CliError(f"未找到日志：{data_dir / (name + '.log')}")
    chunks: list[list[str]] = []
    remaining = count
    used: list[Path] = []
    for path in files:
        if remaining <= 0:
            break
        lines = _read_log_redacted(path).splitlines()
        used.append(path)
        if not lines:
            continue
        take = lines[-remaining:]
        chunks.insert(0, take)
        remaining -= len(take)
    out: list[str] = []
    for chunk in chunks:
        out.extend(chunk)
    return out, used


def _write_bytes_atomic(path: Path, data: bytes, *, force: bool) -> None:
    if path.exists() and not force:
        raise CliError(f"输出文件已存在：{path}（如确认覆盖请加 --force）")
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        os.replace(tmp, path)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _zip_bytes(entries: list[tuple[str, bytes]]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, data in entries:
            zf.writestr(name, data)
    return buf.getvalue()


def _collect_log_entries(data_dir: Path) -> tuple[list[tuple[str, bytes]], list[dict]]:
    files = _log_file_list(data_dir)
    if not files:
        raise CliError(f"数据目录下没有可打包的日志（app.log / ui.log / fatal.log）：{data_dir}")
    entries: list[tuple[str, bytes]] = []
    manifest_files: list[dict] = []
    for path in files:
        text = _read_log_redacted(path)
        data = text.encode("utf-8")
        arcname = f"logs/{path.name}"
        entries.append((arcname, data))
        manifest_files.append({
            "path": arcname,
            "original_size": path.stat().st_size,
            "included_size": len(data),
            "sha256": hashlib.sha256(data).hexdigest(),
        })
    return entries, manifest_files


def _default_output(prefix: str) -> Path:
    return Path.cwd() / f"{prefix}-{_now_stamp()}.zip"


def _do_logs_tail(args: argparse.Namespace) -> int:
    if getattr(args, "db", None) or getattr(args, "uid", None):
        raise CliError("logs 命令只读取数据目录下的日志，不接受 --db / --uid")
    if args.lines < 1 or args.lines > MAX_LINES:
        raise CliError(f"--lines 必须在 1..{MAX_LINES} 之间")
    data_dir = _data_dir(args)
    name = getattr(args, "name_pos", None) or args.name
    lines, used = _tail_logs(data_dir, name, args.lines)
    if args.json:
        _print_json({
            "name": name,
            "data_dir": str(data_dir),
            "files": [p.name for p in used],
            "count": len(lines),
            "lines": lines,
        })
    elif lines:
        sys.stdout.write("\n".join(lines) + "\n")
    return 0


def _do_logs_bundle(args: argparse.Namespace) -> int:
    if getattr(args, "db", None) or getattr(args, "uid", None):
        raise CliError("logs bundle 只打包数据目录下的日志，不接受 --db / --uid")
    data_dir = _data_dir(args)
    entries, files_meta = _collect_log_entries(data_dir)
    manifest = {
        "schema": "eln2-logs-bundle/1",
        "generated_at": _now_utc(),
        "data_dir": str(data_dir),
        "redacted": True,
        "redaction_note": "日志中的 ticket/token/密码/Cookie/Authorization 等已替换为 ***；fatal.log 原生转储无法保证脱敏。",
        "files": files_meta,
    }
    entries.append(("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2).encode("utf-8")))
    out = Path(args.output).expanduser() if args.output else _default_output("eln2-logs")
    _write_bytes_atomic(out, _zip_bytes(entries), force=args.force)
    print(f"已打包 {len(files_meta)} 个日志文件：{out}")
    return 0


def _do_audit_tail(args: argparse.Namespace) -> int:
    if args.limit < 1 or args.limit > MAX_AUDIT_LIMIT:
        raise CliError(f"--limit 必须在 1..{MAX_AUDIT_LIMIT} 之间")
    data_dir = _data_dir(args)
    db = _audit_db(args, data_dir)
    where, params = _audit_filter_sql(args)
    conn = _open_audit(db)
    try:
        items = _audit_rows(conn, where, params, limit=args.limit, newest_first=True)
    finally:
        conn.close()
    if args.json:
        _print_json({"db": str(db), "items": items, "total": len(items)})
        return 0
    header = ["id", "ts", "actor", "action", "kind", "oid", "summary"]
    sys.stdout.write("\t".join(header) + "\n")
    for row in items:
        sys.stdout.write("\t".join(
            "" if row.get(k) is None else str(row.get(k)) for k in header) + "\n")
    return 0


def _do_audit_verify(args: argparse.Namespace) -> int:
    data_dir = _data_dir(args)
    db = _audit_db(args, data_dir)
    conn = _open_audit(db)
    try:
        result = _audit_verify(conn)
    finally:
        conn.close()
    if args.json:
        _print_json({"db": str(db), **result})
    elif result["ok"]:
        anchor = "锚点已启用" if result["anchored"] else "锚点未启用（仅校验链自洽）"
        print(f"审计链校验通过：共 {result['count']} 条，{anchor}")
    else:
        print(f"审计链校验失败：异常位置 id={result['broken_at']}（共 {result['count']} 条，"
              f"{'锚点已启用' if result['anchored'] else '锚点未启用'}）")
    return 0 if result["ok"] else 1


def _export_json_text(db: Path, rows: list[dict], verify: dict, args: argparse.Namespace) -> str:
    payload = {
        "schema": "eln2-audit-export/1",
        "generated_at": _now_utc(),
        "db": str(db),
        "filters": {
            "action": args.action, "kind": args.kind, "actor": args.actor,
            "since": args.since, "until": args.until,
        },
        "verify": verify,
        "count": len(rows),
        "items": rows,
    }
    return json.dumps(payload, ensure_ascii=False, indent=2) + "\n"


def _export_csv_text(rows: list[dict]) -> str:
    buf = io.StringIO(newline="")
    writer = csv.DictWriter(buf, fieldnames=list(CSV_FIELDS), lineterminator="\n",
                            extrasaction="ignore")
    writer.writeheader()
    for row in rows:
        writer.writerow({k: ("" if row.get(k) is None else row.get(k)) for k in CSV_FIELDS})
    return buf.getvalue()


def _do_audit_export(args: argparse.Namespace) -> int:
    data_dir = _data_dir(args)
    db = _audit_db(args, data_dir)
    where, params = _audit_filter_sql(args)
    conn = _open_audit(db)
    try:
        rows = _audit_rows(conn, where, params, newest_first=False)
        verify = _audit_verify(conn)
    finally:
        conn.close()
    if args.format == "json":
        text = _export_json_text(db, rows, verify, args)
    else:
        text = _export_csv_text(rows)
    if args.output:
        out = Path(args.output).expanduser()
        _write_bytes_atomic(out, text.encode("utf-8"), force=args.force)
        print(f"已导出 {len(rows)} 条审计记录：{out}"
              f"（校验：{'通过' if verify['ok'] else '未通过'}）")
    else:
        sys.stdout.write(text)
    if not verify["ok"]:
        print(f"警告：审计链校验未通过（broken_at={verify['broken_at']}）；"
              "导出内容仅作现场留存，请立即排查。", file=sys.stderr)
        return 1
    return 0


def _do_bundle(args: argparse.Namespace) -> int:
    data_dir = _data_dir(args)
    entries: list[tuple[str, bytes]] = []
    log_files: list[dict] = []
    log_error = None
    try:
        log_entries, log_files = _collect_log_entries(data_dir)
        entries.extend(log_entries)
    except CliError as exc:
        log_error = str(exc)

    audit_meta: dict[str, Any] = {"included": False}
    try:
        db = _audit_db(args, data_dir)
        conn = _open_audit(db)
        try:
            rows = _audit_rows(conn, "", [])
            verify = _audit_verify(conn)
        finally:
            conn.close()
        payload = {
            "schema": "eln2-audit-export/1",
            "generated_at": _now_utc(),
            "db": str(db),
            "filters": {},
            "verify": verify,
            "count": len(rows),
            "items": rows,
        }
        entries.append(("audit/audit.json",
                        (json.dumps(payload, ensure_ascii=False, indent=2) + "\n").encode("utf-8")))
        entries.append(("audit/audit.csv", _export_csv_text(rows).encode("utf-8")))
        audit_meta = {"included": True, "db": str(db), "count": len(rows), "verify": verify}
    except CliError as exc:
        audit_meta = {"included": False, "error": str(exc)}
        entries.append(("audit/audit-error.txt", (str(exc) + "\n").encode("utf-8")))

    if not log_files and not audit_meta.get("included"):
        raise CliError(f"没有可打包的日志或审计数据：{data_dir} / {audit_meta.get('error')}")

    manifest = {
        "schema": "eln2-diag-bundle/1",
        "generated_at": _now_utc(),
        "data_dir": str(data_dir),
        "logs": {"included": bool(log_files), "error": log_error, "files": log_files},
        "audit": audit_meta,
        "redaction_note": "日志已脱敏；审计导出为数据库原文，用于追踪/归档，请妥善保管。",
    }
    entries.append(("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2).encode("utf-8")))
    out = Path(args.output).expanduser() if args.output else _default_output("eln2-diag")
    _write_bytes_atomic(out, _zip_bytes(entries), force=args.force)
    print(f"已生成诊断包：{out}（日志 {len(log_files)} 个，审计 {audit_meta.get('count', 0)} 条）")
    return 0


def _common_parent() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(add_help=False)
    p.add_argument("--data-dir", default=argparse.SUPPRESS,
                   help="数据目录（默认 ELN_DATA 或 <项目>/data）")
    p.add_argument("--db", default=argparse.SUPPRESS,
                   help="显式指定审计库 eln.db（与 --uid 互斥；仅 audit/bundle 使用）")
    p.add_argument("--uid", default=argparse.SUPPRESS,
                   help="按账户 id 定位审计库（读取 accounts.json；仅 audit/bundle 使用）")
    return p


def build_parser() -> argparse.ArgumentParser:
    common = _common_parent()
    parser = argparse.ArgumentParser(
        prog="eln_diag.py",
        description="ELN 本机只读诊断/审计工具：看/打包日志、查询/校验/导出审计。",
        epilog=(
            "示例：\n"
            "  python tools\\eln_diag.py logs tail app --lines 200\n"
            "  python tools\\eln_diag.py logs bundle --output D:\\support\\logs.zip\n"
            "  python tools\\eln_diag.py audit tail --limit 100\n"
            "  python tools\\eln_diag.py audit verify\n"
            "  python tools\\eln_diag.py audit export --since 2026-12-01 --format csv --output audit.csv\n"
            "  python tools\\eln_diag.py --data-dir D:\\ELN\\data --uid u_12345678 audit verify\n"
            "  python tools\\eln_diag.py bundle --output D:\\support\\diag.zip"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
        parents=[common],
    )
    sub = parser.add_subparsers(dest="command", required=True)

    logs = sub.add_parser("logs", parents=[common],
                          help="查看/打包日志（只读，输出自动脱敏）")
    logsub = logs.add_subparsers(dest="logs_cmd", required=True)
    lt = logsub.add_parser("tail", parents=[common], help="查看日志尾部（默认 app，含轮转备份）")
    lt.add_argument("name_pos", nargs="?", choices=LOG_BASES,
                    help="日志名位置参数：app（默认）/ ui / fatal（也可用 --name）")
    lt.add_argument("--name", choices=LOG_BASES, default="app",
                    help="日志名：app（默认）/ ui / fatal")
    lt.add_argument("--lines", type=int, default=DEFAULT_LINES,
                    help=f"显示末尾多少行（1..{MAX_LINES}，默认 {DEFAULT_LINES}）")
    lt.add_argument("--json", action="store_true", help="输出 JSON（便于脚本处理）")
    lt.set_defaults(func=_do_logs_tail)

    lb = logsub.add_parser("bundle", parents=[common], help="把已知日志及轮转备份打包成 zip")
    lb.add_argument("--output", "-o", help="输出 zip 路径（默认当前目录 eln2-logs-时间.zip）")
    lb.add_argument("--force", action="store_true", help="允许覆盖已存在的输出文件")
    lb.set_defaults(func=_do_logs_bundle)

    audit = sub.add_parser("audit", parents=[common],
                           help="审计查询/校验/导出（只读；不经过 HTTP API）")
    asub = audit.add_subparsers(dest="audit_cmd", required=True)

    def add_filters(p: argparse.ArgumentParser) -> None:
        p.add_argument("--action", help="按动作精确筛选（如 create/delete/sign）")
        p.add_argument("--kind", help="按对象类型精确筛选（如 sample/reaction/collection）")
        p.add_argument("--actor", help="按操作者精确筛选（账户名或 local）")

    at = asub.add_parser("tail", parents=[common], help="按 id 倒序列出最近审计记录")
    at.add_argument("--limit", type=int, default=200,
                    help=f"最多显示多少条（1..{MAX_AUDIT_LIMIT}，默认 200）")
    add_filters(at)
    at.add_argument("--json", action="store_true", help="输出 JSON")
    at.set_defaults(func=_do_audit_tail)

    av = asub.add_parser("verify", parents=[common], help="逐条重算 SHA-256 链并核对锚点")
    av.add_argument("--json", action="store_true", help="输出 JSON")
    av.set_defaults(func=_do_audit_verify)

    ae = asub.add_parser("export", parents=[common], help="导出审计记录（JSON 含链校验结果）")
    ae.add_argument("--format", choices=("json", "csv"), default="json", help="导出格式（默认 json）")
    ae.add_argument("--output", "-o", help="输出文件路径（不指定则写到标准输出）")
    ae.add_argument("--force", action="store_true", help="允许覆盖已存在的输出文件")
    ae.add_argument("--since", help="起始时间（含）：YYYY-MM-DD 或 ISO 8601；无时区按 UTC")
    ae.add_argument("--until", help="结束时间（含）：YYYY-MM-DD 或 ISO 8601；无时区按 UTC")
    add_filters(ae)
    ae.set_defaults(func=_do_audit_export)

    bd = sub.add_parser("bundle", parents=[common],
                        help="生成综合诊断包：日志 + 审计 JSON/CSV + 链校验结果 + 清单")
    bd.add_argument("--output", "-o", help="输出 zip 路径（默认当前目录 eln2-diag-时间.zip）")
    bd.add_argument("--force", action="store_true", help="允许覆盖已存在的输出文件")
    bd.set_defaults(func=_do_bundle)
    return parser


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
        except Exception:                          # noqa: BLE001
            pass
    args = build_parser().parse_args(argv)
    try:
        return int(args.func(args))
    except CliError as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 1
    except BrokenPipeError:
        return 1
    except OSError as exc:
        print(f"错误：文件读写失败（{exc}）", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
