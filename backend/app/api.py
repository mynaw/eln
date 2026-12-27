# -*- coding: utf-8 -*-
"""P0 的只读 API：集合树、药剂、反应、附件、笔记块、结构式。

约定：
  * 全部 GET，不写库（见 db.connect 的 read-only）。
  * 字段名沿用 22_ELN 的列名，前端直接吃，省一层映射。
  * 结构式统一走 /api/structure/*.svg，带 ETag，前端可以放心缓存。
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Iterator

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel
from fastapi.responses import FileResponse, JSONResponse

from . import chemview
from .attachment_paths import resolve_attachment_path
from .db import connect, loads, one, rows
from .sample_sort import sort_samples
from .config import db_path

router = APIRouter(prefix="/api")

BLOCK_KINDS = ("text", "step", "chem", "table", "calc")
# 图片与 PDF 允许 inline 直接在浏览器打开（不重复下载到磁盘）；
# svg/html/js 等可执行脚本或无法预览的类型一律走附件下载 + nosniff，防同源 XSS。
_INLINE_IMAGE_EXT = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".pdf"}


def get_conn() -> Iterator:
    conn = connect()
    try:
        yield conn
    finally:
        conn.close()


def _collection_paths(conn) -> dict[int, str]:
    """id → "父集合 / 子集合"，用于详情页显示归属。"""
    items = rows(conn.execute("SELECT id, name, parent_id FROM collections"))
    by_id = {r["id"]: r for r in items}
    out: dict[int, str] = {}

    def walk(cid: int, depth: int = 0) -> str:
        if cid not in by_id or depth > 6:
            return ""
        node = by_id[cid]
        parent = walk(node["parent_id"], depth + 1) if node["parent_id"] else ""
        return f"{parent} / {node['name']}" if parent else node["name"]

    for cid in by_id:
        out[cid] = walk(cid)
    return out


def _attachments(conn, owner_type: str, owner_id: int) -> list[dict[str, Any]]:
    attach_dir = Path(db_path()).parent / "attachments"
    items = rows(conn.execute(
        "SELECT id, kind, title, path FROM attachments "
        "WHERE owner_type=? AND owner_id=? ORDER BY id", (owner_type, owner_id)))
    for a in items:
        p = a.get("path") or ""
        resolved = resolve_attachment_path(p, attach_dir) if p else None
        a["exists"] = bool(resolved) and resolved.is_file()
        a["filename"] = os.path.basename(p) if p else ""
        a["size"] = resolved.stat().st_size if a["exists"] else None
    return items


def _blocks(conn, owner_type: str, owner_id: int) -> list[dict[str, Any]]:
    items = rows(conn.execute(
        "SELECT id, kind, content, position, created, updated FROM blocks "
        "WHERE owner_type=? AND owner_id=? ORDER BY position, id", (owner_type, owner_id)))
    out = []
    for b in items:
        out.append({"id": b["id"], "kind": b["kind"], "content": loads(b["content"], {}),
                    "created": b["created"] or "", "updated": b["updated"] or ""})
    return out


def _drawings(conn, owner_type: str, owner_id: int) -> list[dict[str, Any]]:
    return rows(conn.execute(
        "SELECT id, title, kind, smiles, svg FROM drawings "
        "WHERE owner_type=? AND owner_id=? ORDER BY id DESC", (owner_type, owner_id)))


def _collection_filter(value: str | None) -> tuple[str, tuple]:
    """collection=all / orphan / <id> → SQL 片段。"""
    if not value or value == "all":
        return "", ()
    if value == "orphan":
        return " AND {col} IS NULL", ()
    try:
        return " AND {col}=?", (int(value),)
    except ValueError:
        return "", ()


@router.get("/health")
def health() -> dict[str, Any]:
    p = db_path()
    info: dict[str, Any] = {"ok": p.exists(), "db": str(p)}
    if p.exists():
        conn = connect()
        try:
            info["samples"] = conn.execute("SELECT COUNT(*) FROM samples").fetchone()[0]
            info["reactions"] = conn.execute("SELECT COUNT(*) FROM reactions").fetchone()[0]
            info["attachments"] = conn.execute("SELECT COUNT(*) FROM attachments").fetchone()[0]
        finally:
            conn.close()
    return info


@router.get("/collections")
def collections(conn=Depends(get_conn)) -> dict[str, Any]:
    items = rows(conn.execute(
        """SELECT c.id, c.name, c.parent_id,
                  0 AS samples,   -- 药剂是全局库，不归属反应集合
                  (SELECT COUNT(*) FROM reactions r WHERE r.collection_id=c.id) AS reactions
           FROM collections c ORDER BY c.name"""))
    orphan_s = 0   # 药剂是全局库，无「未归属集合」概念
    orphan_r = conn.execute("SELECT COUNT(*) FROM reactions WHERE collection_id IS NULL").fetchone()[0]
    return {"items": items, "orphan": {"samples": orphan_s, "reactions": orphan_r}}


def _tag_filter(alias: str, tags: list[str] | None) -> tuple[str, tuple]:
    """生成按标签名 OR 筛选的 SQL 片段（JSON1 精确比较，兼容特殊字符）。

    查询参数为重复的 tags=a&tags=b（不再用逗号拼接，避免标签名含逗号歧义）。
    """
    names: list[str] = []
    for raw in tags or []:
        name = str(raw or "").strip()
        if name and name not in names:
            names.append(name)
        if len(names) >= 20:
            break
    if not names:
        return "", ()
    clause = (f"EXISTS (SELECT 1 FROM json_each(CASE WHEN json_valid({alias}.tags) "
              f"THEN {alias}.tags ELSE '[]' END) je "
              f"WHERE json_extract(je.value, '$.name') = ?)")
    return " AND (" + " OR ".join(clause for _ in names) + ")", tuple(names)


def _collect_tags(conn, table: str) -> list[dict[str, str]]:
    """汇总一张表里出现过的一组标签（同名取首次颜色）。"""
    seen: dict[str, str] = {}
    for row in conn.execute(f"SELECT tags FROM {table} WHERE tags IS NOT NULL AND tags<>''"):
        try:
            arr = json.loads(row["tags"])
        except (ValueError, TypeError):
            continue
        if not isinstance(arr, list):
            continue
        for t in arr:
            if not isinstance(t, dict):
                continue
            name = str(t.get("name") or "").strip()
            if not name or name in seen:
                continue
            color = str(t.get("color") or "#3b82f6").lower()
            if not (len(color) == 7 and color[0] == "#" and
                    all(c in "0123456789abcdef" for c in color[1:])):
                color = "#3b82f6"
            seen[name] = color
    return [{"name": n, "color": c} for n, c in sorted(seen.items())]


@router.get("/tags")
def all_tags(conn=Depends(get_conn)) -> dict[str, Any]:
    """标签目录：供前端筛选条使用（不受当前标签筛选结果影响）。"""
    return {"ok": True, "samples": _collect_tags(conn, "samples"),
            "reactions": _collect_tags(conn, "reactions")}


@router.get("/samples")
def samples(collection: str | None = None, q: str | None = None,
            tags: list[str] | None = Query(None),
            conn=Depends(get_conn)) -> list[dict[str, Any]]:
    # 药剂是全局库：忽略 collection 参数，恒取全库（仅反应按集合过滤）
    where, args = "", ()
    if q:
        where += " AND (s.name LIKE ? OR s.code LIKE ? OR s.cas LIKE ?)"
        like = f"%{q}%"
        args = args + (like, like, like)
    # 标签筛选：可重复参数 ?tags=a&tags=b，含任一即命中（OR）。
    # 用 SQLite JSON1 按 JSON 值比较，不再对 JSON 文本做 LIKE（引号/反斜杠/逗号标签会漏）。
    tag_sql, tag_args = _tag_filter("s", tags)
    where += tag_sql
    args = args + tag_args
    items = rows(conn.execute(
        f"""SELECT s.id, s.code, s.name, s.cas, s.formula, s.mw, s.purity, s.state,
                   s.location, s.collection_id, s.updated, s.roles, s.tags, s.anomer,
                   CASE WHEN s.molfile IS NOT NULL OR (s.smiles IS NOT NULL AND s.smiles<>'')
                        THEN 1 ELSE 0 END AS has_mol
            FROM samples s WHERE 1=1 {where}""", args))
    # 统一约定：首数字 → 字母 → 中文拼音首字母（同类内自然序），不由录入时间或编号决定
    return sort_samples(items)


@router.get("/reactions")
def reactions(collection: str | None = None, q: str | None = None,
              tags: list[str] | None = Query(None),
              conn=Depends(get_conn)) -> list[dict[str, Any]]:
    where, args = _collection_filter(collection)
    where = where.format(col="r.collection_id")
    if q:
        where += " AND (r.title LIKE ? OR r.code LIKE ?)"
        like = f"%{q}%"
        args = args + (like, like)
    tag_sql, tag_args = _tag_filter("r", tags)
    where += tag_sql
    args = args + tag_args
    items = rows(conn.execute(
        f"""SELECT r.id, r.code, r.title, r.conditions, r.yield_pct, r.tags,
                   r.collection_id, r.updated, r.locked,
                   (SELECT COUNT(*) FROM reaction_components rc WHERE rc.reaction_id=r.id) AS n_comps,
                   (SELECT COUNT(*) FROM attachments a
                     WHERE a.owner_type='reaction' AND a.owner_id=r.id) AS n_atts
            FROM reactions r WHERE 1=1 {where}
            ORDER BY r.code IS NULL, r.code, r.title""", args))
    return items


@router.get("/samples/{sid}")
def sample_detail(sid: int, conn=Depends(get_conn)) -> dict[str, Any]:
    rec = one(conn.execute("SELECT * FROM samples WHERE id=?", (sid,)))
    if rec is None:
        raise HTTPException(404, "药剂不存在")
    rec.pop("molfile", None)              # 结构走 SVG 接口，不往 JSON 里塞大块文本
    return {
        "kind": "sample",
        "record": rec,
        "attachments": _attachments(conn, "sample", sid),
        "drawings": _drawings(conn, "sample", sid),
        "blocks": _blocks(conn, "sample", sid),
        "comps": [],
    }


@router.get("/samples/{sid}/molfile")
def sample_molfile(sid: int, conn=Depends(get_conn)) -> dict[str, Any]:
    """给 Ketcher 预载结构用：优先 molfile，退回 SMILES。"""
    rec = one(conn.execute("SELECT molfile, smiles FROM samples WHERE id=?", (sid,)))
    if rec is None:
        raise HTTPException(404, "药剂不存在")
    return {"molfile": rec.get("molfile") or "", "smiles": rec.get("smiles") or ""}


@router.get("/reactions/{rid}")
def reaction_detail(rid: int, conn=Depends(get_conn)) -> dict[str, Any]:
    rec = one(conn.execute("SELECT * FROM reactions WHERE id=?", (rid,)))
    if rec is None:
        raise HTTPException(404, "反应不存在")
    coll = _collection_paths(conn)
    rec["collection_path"] = coll.get(rec.get("collection_id") or -1, "")
    comps = rows(conn.execute(
        """SELECT rc.id, rc.role, rc.equivalents, rc.amount, rc.unit, rc.actual, rc.label, rc.mw,
                  s.id AS sample_id, s.name AS s_name, s.code AS s_code,
                  s.mw AS s_mw, s.formula AS s_formula,
                  CASE WHEN s.molfile IS NOT NULL OR (s.smiles IS NOT NULL AND s.smiles<>'')
                       THEN 1 ELSE 0 END AS has_mol
           FROM reaction_components rc
           LEFT JOIN samples s ON s.id = rc.sample_id
           WHERE rc.reaction_id=?
           ORDER BY CASE rc.role WHEN '收率' THEN 2 WHEN '产物' THEN 1 ELSE 0 END, rc.id""", (rid,)))
    return {
        "kind": "reaction",
        "record": rec,
        "attachments": _attachments(conn, "reaction", rid),
        "drawings": _drawings(conn, "reaction", rid),
        "blocks": _blocks(conn, "reaction", rid),
        "comps": comps,
    }


def _svg_response(request: Request, svg: str, key: str) -> Response:
    tag = chemview.etag(key)
    # 不能长时间强缓存：新建记录时缓存了空占位图，保存结构后同一 URL 不会
    # 重新请求（浏览器 86400s 内连条件请求都不发），导致一直显示 Fail。
    # 用 no-cache：每次都发条件请求，ETag 生效；本地服务，开销可忽略。
    headers = {"Cache-Control": "no-cache", "ETag": tag}
    if request.headers.get("if-none-match") == tag:
        return Response(status_code=304, headers=headers)
    return Response(content=svg, media_type="image/svg+xml; charset=utf-8", headers=headers)


@router.get("/structure/sample/{sid}.svg")
def structure_sample(sid: int, request: Request, w: int = Query(360, ge=80, le=1200),
                     h: int = Query(260, ge=60, le=900), conn=Depends(get_conn)) -> Response:
    rec = one(conn.execute("SELECT molfile, smiles FROM samples WHERE id=?", (sid,)))
    if rec is None:
        raise HTTPException(404, "药剂不存在")
    if rec.get("molfile"):
        # ETag 必须含 molfile 内容：否则新建药剂时空占位图被缓存，
        # 保存结构后 ETag 不变 → 304 → 浏览器继续显示旧占位图（Fail）。
        return _svg_response(request, chemview.svg_from_molblock(rec["molfile"], w, h),
                             f"mol{sid}-{w}x{h}|{rec['molfile']}")
    if rec.get("smiles"):
        return _svg_response(request, chemview.svg_from_smiles(rec["smiles"], w, h),
                             f"smi{rec['smiles']}-{w}x{h}")
    return _svg_response(request, chemview.svg_from_smiles("", w, h), f"empty{sid}-{w}x{h}")


@router.get("/structure/smiles.svg")
def structure_smiles(request: Request, q: str, w: int = Query(360, ge=40, le=1200),
                     h: int = Query(260, ge=40, le=900)) -> Response:
    return _svg_response(request, chemview.svg_from_smiles(q, w, h), f"smi{q}-{w}x{h}")


@router.get("/attachment/{aid}")
def attachment(aid: int, download: int = 0, conn=Depends(get_conn)):
    """按登记路径发文件；路径来自数据库，不拼接用户输入。

    2026-12-18 审查修复：只有白名单图片允许 inline，其余（html/svg/js 等）
    一律强制 attachment 并 nosniff，避免同源 XSS。
    """
    rec = one(conn.execute("SELECT title, path FROM attachments WHERE id=?", (aid,)))
    if rec is None:
        raise HTTPException(404, "附件登记不存在")
    attach_dir = Path(db_path()).parent / "attachments"
    path = resolve_attachment_path(rec["path"] or "", attach_dir)
    if not path.is_file():
        raise HTTPException(410, "附件文件已不在磁盘上")
    inline_ok = (not download) and path.suffix.lower() in _INLINE_IMAGE_EXT
    resp = FileResponse(
        path,
        filename=rec["title"] or path.name,
        content_disposition_type="inline" if inline_ok else "attachment",
    )
    resp.headers["X-Content-Type-Options"] = "nosniff"
    return resp


class ClientLog(BaseModel):
    message: str
    stack: str | None = None
    url: str | None = None


@router.post("/client-log")
def client_log(p: ClientLog) -> dict:
    """前端 JS 错误回流：不写库，只落 app.log，方便排查白屏。"""
    from .logging_setup import logger

    logger().error("前端错误：%s | %s | stack=%s", p.message, p.url,
                   (p.stack or "")[:1500])
    return {"ok": True}


@router.get("/ui-ready")
def ui_ready(request: Request) -> dict:
    """前端挂载后打一次卡：用来区分「窗口没出现」和「窗口出现了但没渲染」。"""
    from datetime import datetime

    from .config import DATA_DIR

    try:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        with (DATA_DIR / "ui.log").open("a", encoding="utf-8") as fh:
            fh.write(f"{datetime.now().astimezone():%Y-%m-%d %H:%M:%S%z}  {request.headers.get('user-agent','')[:120]}\n")
    except OSError:
        pass
    return {"ok": True}


@router.get("/openapi-hint")
def openapi_hint() -> JSONResponse:
    """前端以后由 OpenAPI 生成客户端，这里给个固定入口方便对照。"""
    return JSONResponse({"schema": "/openapi.json", "docs": "/docs"})


# ---------------------------------------------------------------- 日志查看

_LOG_FILES = {
    "app": "app.log",        # 主日志：启动、慢请求、未捕获异常、前端 JS 错误
    "ui": "ui.log",          # 前端挂载心跳：区分「窗口没出现」与「没渲染」
    "fatal": "fatal.log",    # 解释器级崩溃
}


@router.get("/logs")
def read_logs(request: Request, name: str = Query("app"), lines: int = Query(200)) -> dict:
    """读日志尾部（最多 500 行），供设置页「日志」tab 自查。

    2026-12-19：账户模式下全局日志只给管理员看（普通用户会看到其他账户的路径/信息）。
    """
    from .auth import COOKIE, is_admin, session_user
    from .config import auth_on
    if auth_on() and not is_admin(session_user(request.cookies.get(COOKIE))):
        raise HTTPException(403, "只有管理员能查看全局日志")
    if name not in _LOG_FILES:
        raise HTTPException(400, f"日志只支持 {', '.join(_LOG_FILES)}")
    from .config import DATA_DIR

    lines = max(1, min(lines, 500))
    path = DATA_DIR / _LOG_FILES[name]
    if not path.is_file():
        return {"name": name, "path": str(path), "lines": [], "size": 0}
    data = path.read_text("utf-8", errors="replace")
    tail = data.splitlines()[-lines:]
    stat = path.stat()
    return {"name": name, "path": str(path), "lines": tail, "size": stat.st_size}


@router.post("/logs/open-folder")
def open_logs_folder(request: Request) -> dict:
    """在系统文件管理器里打开数据目录（日志所在处；账户模式下仅管理员）。"""
    from .auth import COOKIE, is_admin, session_user
    from .config import DATA_DIR, auth_on
    if auth_on() and not is_admin(session_user(request.cookies.get(COOKIE))):
        raise HTTPException(403, "只有管理员能打开数据目录")

    DATA_DIR.mkdir(parents=True, exist_ok=True)
    try:
        os.startfile(str(DATA_DIR))              # noqa: S606  Windows 资源管理器
    except Exception as exc:                      # noqa: BLE001
        raise HTTPException(500, f"打开日志目录失败：{exc}")
    return {"ok": True, "path": str(DATA_DIR)}
