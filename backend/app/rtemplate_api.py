# -*- coding: utf-8 -*-
"""结构化反应模板（23 自有，不依赖 22 的 templates 文本片段）。

模板存：预置组分（角色/药剂/当量/单位）、条件、笔记块。
应用模板 = 一步建好反应 + 组分 + 块，省去逐条录入。

扩展点（给后续功能接入）：
  TEMPLATE_HOOKS: list[Callable[[str, dict], None]]
    on_apply —— 应用模板后触发，payload = {rid, template_id, comps, blocks}
    后续功能（自动算当量、跑 Rf/电子效应、签名归档等）注册函数即可挂接。
"""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime
from typing import Any, Callable

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict

from . import audit
from .api import get_conn
from .config import db_path
from .service import open_store
from .collection_lock import guard_collection_unlocked

router = APIRouter(prefix="/api/rtemplates")

Hook = Callable[[str, dict], None]
TEMPLATE_HOOKS: list[Hook] = []


def notify(event: str, payload: dict) -> None:
    for fn in list(TEMPLATE_HOOKS):
        try:
            fn(event, payload)
        except Exception:                          # noqa: BLE001
            pass


def ensure_table(conn=None) -> None:
    """建表（23 自有，老库自动补；不依赖 22 的 SCHEMA）。

    传入 conn 时由调用方负责事务/关闭；不传时自建连接并提交。
    """
    own = conn is None
    if own:
        conn = sqlite3.connect(db_path())
    try:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS reaction_templates (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                name        TEXT NOT NULL,
                conditions  TEXT DEFAULT '',
                components  TEXT NOT NULL DEFAULT '[]',
                blocks      TEXT NOT NULL DEFAULT '[]',
                created     TEXT
            )""")
        if own:
            conn.commit()
    finally:
        if own:
            conn.close()


def _block_content(b: dict) -> dict:
    """模板块 content → 23 块结构。

    * 新模板（2026-12-25 起）：content 是完整块内容对象，原样按 kind 还原，
      step/table/calc/chem 字段不会丢（从当前反应另存模板时不再只剩字符串）。
    * 旧模板：content 是纯字符串——text→md、chem→smiles、step→title、calc→expr。
    """
    kind = b.get("kind") or "text"
    c = b.get("content")
    if isinstance(c, dict):
        d = dict(c)
        if kind == "text":
            d["md"] = str(d.get("md") or "")
        elif kind == "chem":
            d["smiles"] = str(d.get("smiles") or "")
            d.setdefault("caption", "")
        return d
    text = "" if c is None else str(c)
    if kind == "chem":
        return {"smiles": text, "caption": ""}
    if kind == "step":
        return {"title": text, "time": "", "body": "", "done": False}
    if kind == "calc":
        return {"expr": text, "note": ""}
    return {"md": text}


# ---------------------------------------------------------------- 入参
class ComponentSeed(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)

    role: str = "反应物"
    sample_id: int | None = None
    label: str | None = None
    equivalents: float | None = None
    amount: float | None = None
    unit: str | None = None


class BlockSeed(BaseModel):
    kind: str = "text"
    # 旧模板是字符串；新模板传完整块内容对象（dict），两者都接受
    content: Any = ""


class TemplateIn(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)

    name: str
    conditions: str = ""
    components: list[ComponentSeed] = []
    blocks: list[BlockSeed] = []


class ApplyIn(BaseModel):
    title: str
    collection_id: int | None = None
    code: str | None = None


# ---------------------------------------------------------------- 接口
@router.get("")
def list_templates(conn=Depends(get_conn)) -> dict:
    rows = conn.execute(
        "SELECT id, name, conditions, components, blocks, created "
        "FROM reaction_templates ORDER BY id").fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["components"] = json.loads(d.get("components") or "[]")
        d["blocks"] = json.loads(d.get("blocks") or "[]")
        out.append(d)
    return {"ok": True, "items": out}


@router.post("")
def create_template(p: TemplateIn) -> dict:
    if not p.name.strip():
        raise HTTPException(400, "模板名不能为空")
    created = datetime.now().astimezone().isoformat(timespec="minutes")
    with open_store() as (st, _):
        ensure_table(st.conn)
        with st.transaction():
            cur = st.conn.execute(
                "INSERT INTO reaction_templates(name,conditions,components,blocks,created)"
                " VALUES(?,?,?,?,?)",
                (p.name.strip(), p.conditions,
                 json.dumps([c.model_dump() for c in p.components], ensure_ascii=False),
                 json.dumps([b.model_dump() for b in p.blocks], ensure_ascii=False),
                 created))
            tid = cur.lastrowid
            audit.append(st.conn, "create", "reaction_template", tid,
                         f"新建反应模板 {p.name.strip()}")
    return {"ok": True, "id": tid}


@router.delete("/{tid}")
def delete_template(tid: int) -> dict:
    with open_store() as (st, _):
        ensure_table(st.conn)
        st.run("DELETE FROM reaction_templates WHERE id=?", (tid,))
        audit.append(st.conn, "delete", "reaction_template", tid,
                     f"删除反应模板 #{tid}")
    return {"ok": True}


@router.post("/{tid}/apply")
def apply_template(tid: int, p: ApplyIn) -> dict:
    """一键建反应：按模板写入 reactions + reaction_components + blocks。

    统一走 open_store() + Store.transaction()，与常规写接口共用全局写锁、
    默认集合归一、时间格式和事务语义。
    """
    if not p.title.strip():
        raise HTTPException(400, "标题不能为空")
    try:
        with open_store() as (st, _):
            ensure_table(st.conn)
            with st.transaction():
                t = st.one("SELECT * FROM reaction_templates WHERE id=?", (tid,))
                if t is None:
                    raise HTTPException(404, "模板不存在")
                if p.collection_id is not None:
                    crow = st.one("SELECT kind FROM collections WHERE id=?", (p.collection_id,))
                    if crow is None or crow["kind"] != "reaction":
                        raise HTTPException(400, "集合不存在或不是反应库")
                    guard_collection_unlocked(st, p.collection_id)
                else:
                    guard_collection_unlocked(st, st.default_collection_id("reaction"))
                comps = json.loads(t["components"] or "[]")
                blocks = json.loads(t["blocks"] or "[]")
                rid = st.add_reaction(
                    title=p.title.strip(), code=p.code or "",
                    collection_id=p.collection_id, conditions=t["conditions"] or "")
                for c in comps:
                    fields = {k: c.get(k) for k in
                              ("sample_id", "role", "equivalents", "amount", "unit", "label")
                              if c.get(k) is not None}
                    fields.setdefault("role", "反应物")
                    sid = fields.get("sample_id")
                    if sid is not None and st.sample(sid) is None:
                        # 模板引用的药剂已删除：不因外键失败整单回滚，
                        # 回退为手写名称（模板里存了 label 就用 label）。
                        fields.pop("sample_id", None)
                        fields["label"] = fields.get("label") or f"已删除药剂#{sid}"
                    st.add_component(rid, **fields)
                for i, b in enumerate(blocks):
                    st.add_block("reaction", rid, b.get("kind") or "text",
                                 json.dumps(_block_content(b), ensure_ascii=False), i)
                audit.append(st.conn, "create", "reaction", rid,
                             f"应用反应模板 #{tid} 新建反应 {p.title.strip()}",
                             after={"template_id": tid, "components": len(comps),
                                    "blocks": len(blocks)})
    except sqlite3.IntegrityError as exc:
        raise HTTPException(400, "模板引用的药剂不存在或数据不合法") from exc
    except ValueError as exc:
        raise HTTPException(400, "模板内容损坏") from exc

    notify("on_apply", {"rid": rid, "template_id": tid,
                        "comps": comps, "blocks": blocks})
    return {"ok": True, "id": rid, "components": len(comps), "blocks": len(blocks)}
