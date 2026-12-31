# -*- coding: utf-8 -*-
"""与 22_ELN 对齐的进阶功能：检索、模板、版本、绘制、SDF、投料量重算。

全部复用 22_ELN 的实现（chem.substructure_hits / similarity_hits / read_sdf /
write_sdf、stoich.recalc、store.templates / save_snapshot / restore_snapshot），
不另写一套化学逻辑。
"""
from __future__ import annotations

import base64
import json
import os
import shutil
import tempfile
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict
from starlette.background import BackgroundTask

from . import audit, auth, library_import
from .api import get_conn
from .service import guard_unlocked, open_store, require_owner, src_import, structure_fields
from .collection_lock import guard_collection_unlocked

router = APIRouter(prefix="/api")
Owner = Literal["sample", "reaction"]


class CasIn(BaseModel):
    cas: str


@router.post("/resolve-cas")
def resolve_cas(p: CasIn) -> dict:
    """CAS 号 → SMILES + 分子式/分子量（复用 22_ELN 的 caslookup）。

    同步 def 端点跑在 FastAPI 线程池里，联网查询不会卡住事件循环。
    不碰数据库，所以不需要写锁；解析出的 SMILES 由前端回填到药剂表单。
    """
    caslookup = src_import("caslookup")
    smi, source = caslookup.resolve(p.cas)
    if not smi:
        raise HTTPException(400, source or "CAS 解析失败")
    chem = src_import("chem")
    from .service import structure_fields

    fields = structure_fields(chem, smi)
    return {"cas": caslookup._clean(p.cas), "smiles": fields["smiles"],
            "formula": fields["formula"], "mw": fields["mw"], "source": source}


# ---------------------------------------------------------------- 日历（记录时间）

@router.get("/calendar")
def calendar_events(year: int = Query(...), month: int = Query(...),
                    tz: str | None = Query(None, description="IANA 时区名，默认本机"),
                    conn=Depends(get_conn)) -> dict:
    """按月列出建记录时间（samples/reactions.created），对齐 22_ELN 的 calwin。

    返回 {events: {"2026-11-25": [{kind,id,title,time}]}, ...}。
    带时区偏移的 ISO 时间按 ``tz`` 换算；历史无时区字符串按本机时区解释。
    一个月上限 200 条，够翻历史；按真实时刻升序。
    """
    if not (1 <= month <= 12):
        raise HTTPException(400, "月份要在 1–12 之间")
    if tz:
        try:
            from zoneinfo import ZoneInfo
            target = ZoneInfo(tz)
        except Exception:  # noqa: BLE001
            raise HTTPException(400, "未知的时区名")
    else:
        target = None
    parse_ts = src_import("store_schema").parse_ts
    prefix = f"{year:04d}-{month:02d}-"
    events: dict[str, list[dict]] = {}
    sqls = (
        ("sample", "SELECT id, name AS title, created FROM samples"),
        ("reaction", "SELECT id, title, created FROM reactions"),
    )
    items: list[tuple[float, str, int, str, str]] = []
    for kind, sql in sqls:
        for r in conn.execute(sql):
            dt = parse_ts(r["created"])
            if dt is None:
                continue
            local = dt.astimezone(target) if target else dt.astimezone()
            day = local.strftime("%Y-%m-%d")
            if not day.startswith(prefix):
                continue
            items.append((dt.timestamp(), kind, r["id"], r["title"] or "",
                          f"{day} {local:%H:%M}"))
    items.sort(key=lambda x: x[0])
    for _, kind, oid, title, day_time in items[:200]:
        day, hm = day_time[:10], day_time[11:]
        events.setdefault(day, []).append({
            "kind": kind, "id": oid, "title": title, "time": hm,
        })
    return {"events": events, "year": year, "month": month}


# ---------------------------------------------------------------- 检索

def _search_tag_names(tags: list[str] | None) -> list[str]:
    """与 /api/samples 相同的标签名规范化：去空白、去重、最多 20 个。"""
    names: list[str] = []
    for raw in tags or []:
        name = str(raw or "").strip()
        if name and name not in names:
            names.append(name)
        if len(names) >= 20:
            break
    return names


def _row_matches_tags(raw, names: list[str]) -> bool:
    """OR 语义：记录 tags JSON 中任一名称命中即可（与 _tag_filter 一致）。"""
    if not names:
        return True
    try:
        arr = json.loads(raw) if isinstance(raw, str) else (raw or [])
    except (ValueError, TypeError):
        return False
    if not isinstance(arr, list):
        return False
    have = {str(t.get("name") or "").strip() for t in arr if isinstance(t, dict)}
    return any(name in have for name in names)


@router.get("/search")
def search(q: str = Query(..., min_length=1), mode: str = "text",
           collection: str | None = None, tags: list[str] | None = Query(None),
           limit: int = 80) -> dict:
    """文本 / 子结构 / 相似度三种检索。返回统一的 {kind,id,title,sub,score} 列表。

    2026-12-30 双库：药剂库与反应库同级互不隶属、id 空间重叠，按 collection
    所属类型自动决定检索药剂库还是反应库；collection=all 时才同时检索两类。
    子结构/相似度模式还接受与列表相同的重复 ``tags`` 参数，按 OR 语义筛选命中样品。
    """
    q = q.strip()
    if not q:
        return {"items": []}
    limit = max(1, min(int(limit or 80), 500))
    wanted_tags = _search_tag_names(tags)
    coll_id = None
    coll_mode = "all"
    if collection and collection not in ("all", ""):
        if collection == "orphan":
            coll_mode = "orphan"
        else:
            try:
                coll_id = int(collection)
            except ValueError:
                raise HTTPException(400, "collection 参数不合法：应为 all / orphan / 数字集合 id")
            coll_mode = "id"

    with open_store(write=False) as (st, chem):
        coll_kind = None
        if coll_mode == "id":
            crow = st.one("SELECT kind FROM collections WHERE id=?", (coll_id,))
            coll_kind = crow["kind"] if crow else None
            if coll_kind not in ("sample", "reaction"):
                return {"items": [], "mode": mode}
        want_samples = coll_kind in (None, "sample")
        want_reactions = coll_kind in (None, "reaction")
        like = f"%{q}%"
        # 笔记块按所属记录所在库过滤（两类库 id 重叠，不能只按 owner_id）
        if coll_kind == "sample":
            b_where = ["content LIKE ?",
                       "owner_type='sample' AND owner_id IN (SELECT id FROM samples WHERE collection_id"
                       + ("=?" if coll_mode == "id" else " IS NULL") + ")"]
            b_args: list = [like] + ([coll_id] if coll_mode == "id" else [])
        elif coll_kind == "reaction":
            b_where = ["content LIKE ?",
                       "owner_type='reaction' AND owner_id IN (SELECT id FROM reactions WHERE collection_id"
                       + ("=?" if coll_mode == "id" else " IS NULL") + ")"]
            b_args = [like] + ([coll_id] if coll_mode == "id" else [])
        elif coll_mode == "orphan":
            b_where = ["content LIKE ?",
                       "((owner_type='sample' AND owner_id IN (SELECT id FROM samples WHERE collection_id IS NULL)) "
                       "OR (owner_type='reaction' AND owner_id IN (SELECT id FROM reactions WHERE collection_id IS NULL)))"]
            b_args = [like]
        else:
            b_where, b_args = ["content LIKE ?"], [like]

        if mode in ("sub", "sim"):
            if not want_samples:
                return {"items": [], "mode": mode}
            msql = "SELECT id, name, code, molfile FROM samples WHERE molfile IS NOT NULL"
            margs: tuple = ()
            if coll_mode == "id":
                msql += " AND collection_id=?"
                margs = (coll_id,)
            elif coll_mode == "orphan":
                msql += " AND collection_id IS NULL"
            records = [dict(r) for r in st.q(msql, margs)]
            scores: dict[int, float] = {}
            if mode == "sub":
                try:
                    ids = chem.substructure_hits(q, records)
                except Exception as exc:              # noqa: BLE001
                    raise HTTPException(400, f"子结构查询失败：{exc}")
            else:
                try:
                    hits = chem.similarity_hits(q, records, 0.30)
                except Exception as exc:              # noqa: BLE001
                    raise HTTPException(400, f"相似度查询失败：{exc}")
                scores = {int(i): float(s) for i, s in hits}
                ids = [i for i, _ in hits]
            items = []
            for sid in ids:
                row = st.sample(sid)
                if not row:
                    continue
                if wanted_tags and not _row_matches_tags(row["tags"], wanted_tags):
                    continue
                items.append({
                    "kind": "sample",
                    "id": row["id"],
                    "title": row["name"],
                    "sub": " · ".join(x for x in (row["code"], row["formula"]) if x),
                    "score": scores.get(int(sid)),
                })
                if len(items) >= limit:
                    break
            return {"items": items, "mode": mode}

        # 文本检索：三类结果各自在 SQL 里先按库过滤，再 LIMIT，
        # 避免别的库挤掉当前库的命中；最后按配额交错合并。
        s_items = []
        if want_samples:
            s_where = ["(name LIKE ? OR name_en LIKE ? OR code LIKE ? OR cas LIKE ? OR note LIKE ?)"]
            s_args: list = [like] * 5
            if coll_mode == "id":
                s_where.append("collection_id=?")
                s_args.append(coll_id)
            elif coll_mode == "orphan":
                s_where.append("collection_id IS NULL")
            s_rows = st.q(f"""SELECT id, name, code, cas, formula FROM samples
                              WHERE {' AND '.join(s_where)}
                              ORDER BY id DESC LIMIT ?""", (*s_args, limit))
            s_items = [{"kind": "sample", "id": r["id"], "title": r["name"],
                        "sub": " · ".join(x for x in (r["code"], r["formula"], r["cas"]) if x),
                        "score": None} for r in s_rows]
        r_items = []
        if want_reactions:
            r_where = ["(title LIKE ? OR code LIKE ? OR procedure LIKE ? OR note LIKE ?)"]
            r_args: list = [like] * 4
            if coll_mode == "orphan":
                r_where.append("collection_id IS NULL")
            elif coll_mode == "id":
                r_where.append("collection_id=?")
                r_args.append(coll_id)
            r_rows = st.q(f"""SELECT id, title, code, conditions FROM reactions
                              WHERE {' AND '.join(r_where)}
                              ORDER BY id DESC LIMIT ?""", (*r_args, limit))
            r_items = [{"kind": "reaction", "id": r["id"], "title": r["title"],
                        "sub": " · ".join(x for x in (r["code"], r["conditions"]) if x),
                        "score": None} for r in r_rows]
        b_rows = st.q(f"""SELECT id, owner_type, owner_id, content FROM blocks
                          WHERE {' AND '.join(b_where)}
                          ORDER BY id DESC LIMIT ?""", (*b_args, limit))
        b_items = []
        for r in b_rows:
            content = r["content"] or ""
            pos = content.find(q)
            snippet = content[max(0, pos - 20):pos + 40].replace("\n", " ")
            b_items.append({"kind": r["owner_type"], "id": r["owner_id"],
                            "title": f"笔记：{snippet}",
                            "sub": "命中笔记块", "score": None})
        out: list[dict] = []
        for i in range(limit):
            for lst in (s_items, r_items, b_items):
                if i < len(lst):
                    out.append(lst[i])
                    if len(out) >= limit:
                        break
            if len(out) >= limit:
                break
        return {"items": out[:limit], "mode": "text"}

# ---------------------------------------------------------------- 模板

class TemplateIn(BaseModel):
    name: str
    content: str
    kind: str = "reaction"


class TemplatePatch(BaseModel):
    name: str | None = None
    content: str | None = None
    kind: str | None = None


@router.get("/templates")
def list_templates(kind: str = "reaction") -> list[dict]:
    with open_store(write=False) as (st, _):
        return [dict(r) for r in st.templates(kind)]


@router.post("/templates")
def create_template(p: TemplateIn) -> dict:
    if not p.name.strip() or not p.content.strip():
        raise HTTPException(400, "模板名与内容都不能为空")
    with open_store() as (st, _):
        tid = st.add_template(p.name.strip(), p.content, p.kind)
        audit.append(st.conn, "create", "template", tid, f"新建模板 {p.name.strip()}",
                     after={"name": p.name.strip(), "kind": p.kind})
    return {"ok": True, "id": tid}


@router.patch("/templates/{tid}")
def patch_template(tid: int, p: TemplatePatch) -> dict:
    with open_store() as (st, _):
        fields = {k: v for k, v in p.model_dump(exclude_unset=True).items() if v is not None}
        if fields:
            st.update_template(tid, **fields)
            audit.append(st.conn, "update", "template", tid,
                         f"修改模板 #{tid}：{','.join(fields.keys())}", after=fields)
    return {"ok": True}


@router.delete("/templates/{tid}")
def delete_template(tid: int) -> dict:
    with open_store() as (st, _):
        st.delete_template(tid)
        audit.append(st.conn, "delete", "template", tid, f"删除模板 #{tid}")
    return {"ok": True}


# ---------------------------------------------------------------- 版本

@router.get("/versions/{kind}/{oid}")
def list_versions(kind: Owner, oid: int) -> dict:
    with open_store(write=False) as (st, _):
        items = []
        for k in ("save", "before_restore", "finalize"):
            snap = st.get_snapshot(kind, oid, k)
            if snap:
                items.append({
                    "kind": k,
                    "created": snap.get("created"),
                    "fields": snap.get("fields") or {},
                    "n_blocks": len(snap.get("blocks") or []),
                    "n_drawings": len(snap.get("drawings") or []),
                    "n_components": len(snap.get("components") or []),
                    "n_attachments": len(snap.get("attachments") or []),
                })
        return {"items": items}


class RestoreIn(BaseModel):
    which: str = "save"


@router.post("/versions/{kind}/{oid}/restore")
def restore_version(kind: Owner, oid: int, p: RestoreIn) -> dict:
    # 2026-12-19 审查修复：只允许恢复「改动前(save) / 定稿(finalize)」快照；
    # sign / delete 快照不在这里恢复（界面上也不展示），避免误用删除快照。
    if p.which not in ("save", "finalize"):
        raise HTTPException(400, "只能恢复 save / finalize 快照")
    with open_store() as (st, _):
        with st.transaction():
            guard_unlocked(st, kind, oid)
            # 恢复前先把「当前状态」也留一份（不覆盖 save/finalize 目标快照），
            # 这样恢复本身也能反悔。
            before = st.sample(oid) if kind == "sample" else st.reaction(oid)
            before_name = ((before["name"] if kind == "sample" else before["title"])
                           if before else None)
            st.save_snapshot(kind, oid, "before_restore")
            ok = st.restore_snapshot(kind, oid, p.which)
            if not ok:
                raise HTTPException(400, "没有可恢复的快照")
            after = st.sample(oid) if kind == "sample" else st.reaction(oid)
            after_name = ((after["name"] if kind == "sample" else after["title"])
                          if after else None)
            audit.append(st.conn, "restore", kind, oid,
                         f"恢复 {kind} #{oid} 的 {p.which} 快照",
                         before={"name": before_name},
                         after={"name": after_name, "which": p.which})
    return {"ok": True}


# ---------------------------------------------------------------- 绘制

class DrawingIn(BaseModel):
    owner_type: Owner
    owner_id: int
    title: str = ""
    kind: str = "structure"
    smiles: str = ""
    data: str = ""
    ket: str = ""
    svg: str = ""
    png: str = ""


class DrawingPatch(BaseModel):
    title: str | None = None
    kind: str | None = None
    smiles: str | None = None
    data: str | None = None
    ket: str | None = None
    svg: str | None = None
    png: str | None = None


@router.get("/drawings/{did}")
def get_drawing(did: int) -> dict:
    with open_store(write=False) as (st, _):
        row = st.drawing(did)
        if not row:
            raise HTTPException(404, "绘制不存在")
        return {k: row[k] for k in row.keys()}


@router.post("/drawings")
def create_drawing(p: DrawingIn) -> dict:
    with open_store() as (st, _):
        require_owner(st, p.owner_type, p.owner_id)
        guard_unlocked(st, p.owner_type, p.owner_id)
        with st.transaction():
            st.save_snapshot(p.owner_type, p.owner_id, "save")
            did = st.add_drawing(p.owner_type, p.owner_id, p.title, p.kind, p.data, p.smiles,
                                 p.ket, p.svg, p.png)
            audit.append(st.conn, "create", "drawing", did,
                         f"{p.owner_type} #{p.owner_id} 新增绘制（{p.kind}）",
                         after={"owner_type": p.owner_type, "owner_id": p.owner_id,
                                "kind": p.kind, "title": p.title})
    return {"ok": True, "id": did}


@router.patch("/drawings/{did}")
def patch_drawing(did: int, p: DrawingPatch) -> dict:
    with open_store() as (st, _):
        row = st.drawing(did)
        if not row:
            raise HTTPException(404, "绘制不存在")
        guard_unlocked(st, row["owner_type"], row["owner_id"])
        fields = {k: v for k, v in p.model_dump(exclude_unset=True).items() if v is not None}
        if fields:
            with st.transaction():
                st.save_snapshot(row["owner_type"], row["owner_id"], "save")
                old = dict(row)
                st.update_drawing(did, **fields)
                audit.append(st.conn, "update", "drawing", did,
                             f"修改绘制 #{did}（{','.join(fields.keys())}）",
                             before={"title": old.get("title"), "kind": old.get("kind")},
                             after={"title": fields.get("title", old.get("title")),
                                    "kind": fields.get("kind", old.get("kind"))})
    return {"ok": True}


@router.delete("/drawings/{did}")
def delete_drawing(did: int) -> dict:
    with open_store() as (st, _):
        row = st.drawing(did)
        if not row:
            return {"ok": True}
        guard_unlocked(st, row["owner_type"], row["owner_id"])
        with st.transaction():
            st.save_snapshot(row["owner_type"], row["owner_id"], "save")
            st.delete_drawing(did)
            audit.append(st.conn, "delete", "drawing", did, f"删除绘制 #{did}",
                         before={"owner_type": row["owner_type"], "owner_id": row["owner_id"],
                                 "title": row["title"], "kind": row["kind"]})
    return {"ok": True}


# ---------------------------------------------------------------- SDF

class SdfIn(BaseModel):
    name: str = "import.sdf"
    b64: str
    collection_id: int | None = None


SDF_MAX_BYTES = 5 * 1024 * 1024
SDF_MAX_RECORDS = 1000


@router.post("/import/sdf")
def import_sdf(p: SdfIn) -> dict:
    raw = p.b64.split(",", 1)[1] if p.b64.startswith("data:") else p.b64
    try:
        blob = base64.b64decode(raw)
    except Exception:                                 # noqa: BLE001
        raise HTTPException(400, "base64 解码失败")
    if not blob:
        raise HTTPException(400, "文件为空")
    if len(blob) > SDF_MAX_BYTES:
        raise HTTPException(413, "SDF 文件上限 5 MB")
    me = auth.current()
    if me:
        blocker = auth.quota_blocker(me["id"], len(blob) / (1024 * 1024))
        if blocker:
            raise HTTPException(413, blocker)

    tmpdir = tempfile.mkdtemp(prefix="eln2-sdf-")
    path = os.path.join(tmpdir, os.path.basename(p.name) or "import.sdf")
    try:
        with open(path, "wb") as fh:
            fh.write(blob)
        with open_store() as (st, chem):
            rows = chem.read_sdf(path)
            if not rows:
                raise HTTPException(400, "这个 SDF 里没有可用结构")
            if len(rows) > SDF_MAX_RECORDS:
                raise HTTPException(400, f"一次最多导入 {SDF_MAX_RECORDS} 条结构")
            guard_collection_unlocked(st, st.default_collection_id("sample"))
            n = 0
            with st.transaction():
                for row in rows:
                    kw = {k: v for k, v in row.items() if v not in (None, "")}
                    kw.setdefault("name", f"导入结构 {n + 1}")
                    st.add_sample(**kw)
                    n += 1
                audit.append(st.conn, "import", "sample", None,
                             f"SDF 导入 {n} 条（{p.name}）",
                             after={"filename": p.name, "imported": n})
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)
    return {"ok": True, "imported": n}


class LibraryIn(BaseModel):
    name: str = "import"
    b64: str
    collection_id: int | None = None
    table: str | None = None        # SQLite：指定表名（默认自动挑含 SMILES/名称 的表）
    sheet: str | None = None        # Excel：指定工作表（默认活动/第一张）


@router.post("/import/library")
def import_library(p: LibraryIn) -> dict:
    """通用药剂库导入：SDF/MOL/SMILES/CSV/TSV/XLSX/JSON/SQLite。

    字段按中文/英文列名别名映射到 samples 列（未识别列并入 note）；有 SMILES 时
    用 RDKit 补算 molfile/formula/mw。上限 20MB / 5000 条，账户模式下检查配额。
    """
    raw = p.b64.split(",", 1)[1] if p.b64.startswith("data:") else p.b64
    try:
        blob = base64.b64decode(raw)
    except Exception:                                 # noqa: BLE001
        raise HTTPException(400, "base64 解码失败")
    if not blob:
        raise HTTPException(400, "文件为空")
    ext = os.path.splitext(os.path.basename(p.name or ""))[1].lower()
    if ext not in library_import.SUPPORTED_EXTENSIONS:
        raise HTTPException(
            415, "不支持的格式：" + (ext or "(无扩展名)") + "；支持 " +
            " ".join(library_import.SUPPORTED_EXTENSIONS))
    if len(blob) > library_import.LIBRARY_MAX_BYTES:
        raise HTTPException(
            413, f"文件上限 {library_import.LIBRARY_MAX_BYTES // (1024 * 1024)} MB")
    me = auth.current()
    if me:
        blocker = auth.quota_blocker(me["id"], len(blob) / (1024 * 1024))
        if blocker:
            raise HTTPException(413, blocker)

    tmpdir = tempfile.mkdtemp(prefix="eln2-import-")
    path = os.path.join(tmpdir, "upload" + ext)
    n = skipped = struct_failed = 0
    fmt = ext.lstrip(".")
    if fmt in ("db", "sqlite3"):
        fmt = "sqlite"
    elif fmt in ("smiles",):
        fmt = "smi"
    elif fmt == "sd":
        fmt = "sdf"
    try:
        with open(path, "wb") as fh:
            fh.write(blob)
        # 解析、映射、结构计算都在写锁外完成（最多 5001 条，列表大小有界），
        # 只有最终入库才进 open_store 写锁，避免大文件解析拖住其他写请求。
        chem_mod = src_import("chem")
        max_records = library_import.LIBRARY_MAX_RECORDS
        prepared: list[dict] = []
        total = 0
        truncated = False
        try:
            # 多读一条用于探测「是否超限」；真正入库仍以 LIBRARY_MAX_RECORDS 为界
            raw_rows = library_import.load_rows(
                path, p.name, chem_mod, table=p.table, sheet=p.sheet,
                limit=max_records + 1)
            for idx, raw_row in enumerate(raw_rows, 1):
                if idx > max_records:
                    truncated = True
                    break
                total = idx
                row = library_import.map_row(raw_row, idx)
                if not row:
                    skipped += 1
                    continue
                src = row.get("molfile") or row.get("smiles")
                need_calc = bool(src) and not (
                    row.get("molfile") and row.get("smiles")
                    and row.get("formula") and row.get("mw") is not None)
                if need_calc:
                    try:
                        row.update(structure_fields(chem_mod, src))
                    except HTTPException as exc:
                        if fmt == "smi":
                            skipped += 1        # .smi 行内容就是 SMILES，无效则跳过
                            continue
                        struct_failed += 1
                clean = {k: v for k, v in row.items()
                         if k in library_import.SAMPLE_COLUMNS
                         and v not in (None, "")}
                clean.setdefault("name", f"导入药剂 {len(prepared) + 1}")
                prepared.append(clean)
        except ValueError as exc:
            raise HTTPException(400, str(exc))
        except Exception as exc:                  # noqa: BLE001
            # 损坏文件 / 意外解析错误统一转 400，不抛 500
            raise HTTPException(400, "解析文件失败：" + str(exc))
        if total == 0:
            raise HTTPException(400, "文件里没有可用记录")
        if truncated:
            raise HTTPException(
                400, f"记录超过 {max_records} 条，请拆分后分次导入")
        with open_store() as (st, _):
            if p.collection_id is not None:
                crow = st.one("SELECT kind FROM collections WHERE id=?", (p.collection_id,))
                if crow is None or crow["kind"] != "sample":
                    raise HTTPException(400, "目标药剂库不存在或不是药剂库")
                guard_collection_unlocked(st, p.collection_id)
            with st.transaction():
                imported_ids: list[int] = []
                for clean in prepared:
                    if p.collection_id is not None:
                        clean["collection_id"] = p.collection_id
                    imported_ids.append(st.add_sample(**clean))
                    n += 1
                audit.append(st.conn, "import", "sample", None,
                             f"药剂库导入 {n} 条（{p.name}）",
                             after={"filename": p.name, "format": fmt,
                                    "imported": n, "first_ids": imported_ids[:20]})
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)
    return {"ok": True, "format": fmt, "total": total, "imported": n,
            "skipped": skipped, "structure_failed": struct_failed,
            "truncated": truncated}


@router.get("/export/sdf")
def export_sdf(collection: str | None = None):
    # 支持按药剂库导出（collection=all 或空为全库）
    with open_store(write=False) as (st, chem):
        sql = "SELECT id, name, code, molfile FROM samples WHERE molfile IS NOT NULL"
        args: tuple = ()
        if collection and collection not in ("all", ""):
            if collection == "orphan":
                sql += " AND collection_id IS NULL"
            else:
                try:
                    cid = int(collection)
                except ValueError:
                    raise HTTPException(400, "collection 参数不合法")
                sql += " AND collection_id=?"
                args = (cid,)
        rows = [dict(r) for r in st.q(sql, args)]
        if not rows:
            raise HTTPException(400, "没有带结构的记录可导出")
        full = []
        anomer_mod = src_import("anomer")
        for r in rows:
            extra = st.sample(r["id"])
            if extra is not None:
                extra = dict(extra)
                r.update({"code": extra.get("code"), "cas": extra.get("cas"),
                          "smiles": extra.get("smiles"), "formula": extra.get("formula")})
                try:
                    label = anomer_mod.describe(extra)
                except Exception:                   # noqa: BLE001
                    label = ""
                if label:
                    r["anomer"] = label
            full.append(r)
        tmpdir = tempfile.mkdtemp(prefix="eln2-sdf-out-")
        path = os.path.join(tmpdir, "ELN2-structures.sdf")
        chem.write_sdf(path, full)
        return FileResponse(
            path, media_type="chemical/x-mdl-sdfile", filename="ELN2-structures.sdf",
            background=BackgroundTask(shutil.rmtree, tmpdir, True),
        )


# ---------------------------------------------------------------- 投料量重算

class RecalcIn(BaseModel):
    component_id: int
    mode: Literal["amount", "equiv"] = "amount"


class YieldIn(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)

    mass_g: float | None = None
    product_mw: float | None = None
    base_eq: float = 1.0


@router.post("/reactions/{rid}/yield")
def compute_yield(rid: int, p: YieldIn) -> dict:
    """按「当量 = base_eq 的基准行」算收率，只读不写库。"""
    with open_store(write=False) as (st, _):
        stoich = src_import("stoich")
        rows = [dict(r) for r in st.components(rid)]
        return stoich.yield_from_mass(rows, p.mass_g, p.product_mw, p.base_eq)


@router.post("/reactions/{rid}/recalc")
def recalc_feed(rid: int, p: RecalcIn) -> dict:
    with open_store() as (st, _):
        # 读组分与写回在同一事务内，避免算到一半被其它请求改掉
        with st.transaction():
            guard_unlocked(st, "reaction", rid)
            stoich = src_import("stoich")
            rows = [dict(r) for r in st.components(rid)]
            updates, note = stoich.recalc(rows, p.component_id, p.mode)
            if updates:
                st.save_snapshot("reaction", rid, "save")
            for cid, fields in updates:
                st.update_component(cid, **fields)
            if updates:
                audit.append(st.conn, "update", "reaction", rid,
                             f"按基准重算投料量（{p.mode}，修改 {len(updates)} 行）",
                             after={"mode": p.mode, "changed": len(updates)})
    return {"ok": True, "changed": len(updates), "note": note}
