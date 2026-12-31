# -*- coding: utf-8 -*-
"""Store 的域Mixin：由 store.py 按职责拆分，方法体保持一致。"""
from __future__ import annotations

from store_schema import now
import json
import os
import reaction_roles
import sqlite3


class StoreMetaMixin:
    def get_meta(self, key: str, default=None):
        row = self.one("SELECT value FROM meta WHERE key=?", (key,))
        return row["value"] if row else default

    def set_meta(self, key: str, value):
        self.run("""INSERT INTO meta(key, value) VALUES (?,?)
                    ON CONFLICT(key) DO UPDATE SET value=excluded.value""",
                 (key, str(value)))

    def stats(self) -> dict:
        g = lambda sql: self.one(sql)[0]
        return {
            "samples": g("SELECT COUNT(*) FROM samples"),
            "reactions": g("SELECT COUNT(*) FROM reactions"),
            "attachments": g("SELECT COUNT(*) FROM attachments"),
            "drawings": g("SELECT COUNT(*) FROM drawings"),
            "blocks": g("SELECT COUNT(*) FROM blocks"),
            "collections": g("SELECT COUNT(*) FROM collections"),
        }

    # ------------------------------------------------------------ 记录版本快照（保险）
    # 成熟方案：LWW 寄存器。主键 (owner_type, owner_id, kind) + INSERT OR REPLACE，
    # 保证每种记录每种类型只保留「最新一份」，天然防堆积、无竞态。
    def save_snapshot(self, owner_type: str, oid: int, kind: str):
        """把当前记录整份序列化成快照，按 LWW 覆盖同键旧快照（只留最新）。"""
        _volatile = {"id", "created", "updated", "locked", "locked_at"}
        if owner_type == "sample":
            row = self.sample(oid)
            if not row:
                return None
            payload = {
                # 2026-12-19：收全量业务字段（含 roles/supplier/hazard 等安全字段），仅排除运行时字段
                "fields": {k: row[k] for k in row.keys() if k not in _volatile},
                "drawings": [dict(d) for d in self.drawings("sample", oid)],
                "blocks": [dict(b) for b in self.blocks("sample", oid)],
                "attachments": [dict(a) for a in self.attachments("sample", oid)],
            }
        else:
            row = self.reaction(oid)
            if not row:
                return None
            payload = {
                "fields": {k: row[k] for k in row.keys() if k not in _volatile},
                "components": [dict(c) for c in self.components(oid)],
                "drawings": [dict(d) for d in self.drawings("reaction", oid)],
                "blocks": [dict(b) for b in self.blocks("reaction", oid)],
                "attachments": [dict(a) for a in self.attachments("reaction", oid)],
            }
        self.run("""INSERT OR REPLACE INTO record_versions
                       (owner_type, owner_id, kind, created, data)
                    VALUES (?,?,?,?,?)""",
                 (owner_type, oid, kind, now(),
                  json.dumps(payload, ensure_ascii=False)))
        return payload

    def get_snapshot(self, owner_type: str, oid: int, kind: str | None = None):
        """取最新快照。kind 省略时取 created 最新的一份（save/finalize 二选一）。"""
        if kind:
            row = self.one(
                "SELECT * FROM record_versions "
                "WHERE owner_type=? AND owner_id=? AND kind=?",
                (owner_type, oid, kind))
        else:
            row = self.one(
                "SELECT * FROM record_versions "
                "WHERE owner_type=? AND owner_id=? ORDER BY created DESC LIMIT 1",
                (owner_type, oid))
        if not row:
            return None
        data = json.loads(row["data"])
        data["kind"] = row["kind"]
        data["created"] = row["created"]
        return data

    def restore_snapshot(self, owner_type: str, oid: int,
                         kind: str | None = None) -> bool:
        """把快照写回活记录（恢复字段 + 组成/绘制/笔记块）。

        不动 id / created / locked / locked_at：恢复不会解除定稿，也不改归属时间。
        附件文件不在此快照内（仅记路径），恢复时保留现有附件，不回滚文件。

        2026-12-19 审查修复：
        * 不再自己 conn.commit()，由调用方 `with st.transaction():` 包住整段；
        * 若记录已被删除（delete 快照），按原 id 重建主记录再恢复子表，
          避免 UPDATE 影响 0 行却把 blocks/drawings 挂到不存在的 owner 上产生孤儿。
        """
        snap = self.get_snapshot(owner_type, oid, kind)
        if not snap:
            return False
        fields = dict(snap["fields"])
        fields.pop("id", None)
        if owner_type == "sample":
            fields.pop("collection_id", None)     # 恢复内容但不搬动药剂当前所属库
        fields["updated"] = now()
        if owner_type == "sample":
            if self.sample(oid) is None:
                f = dict(fields)
                f.pop("created", None)
                f["created"] = now()
                cols = ["id"] + list(f)
                marks = ", ".join("?" * len(cols))
                self.run(f"INSERT INTO samples({', '.join(cols)}) VALUES ({marks})",
                         tuple([oid] + list(f.values())))
            else:
                self.update_sample(oid, **fields)
            self.clear_blocks("sample", oid)
            for b in snap.get("blocks", []):
                self.add_block("sample", oid, kind=b.get("kind", "text"),
                               content=b.get("content", "{}"),
                               position=b.get("position", 0),
                               created=b.get("created") or None,
                               updated=b.get("updated") or None)
            self.conn.execute(
                "DELETE FROM drawings WHERE owner_type='sample' AND owner_id=?",
                (oid,))
            for d in snap.get("drawings", []):
                self.add_drawing("sample", oid, title=d.get("title", ""),
                                kind=d.get("kind", "structure"),
                                data=d.get("data", ""), smiles=d.get("smiles", ""),
                                ket=d.get("ket", ""), svg=d.get("svg", ""),
                                png=d.get("png", ""))
            if "attachments" in snap:
                self.conn.execute(
                    "DELETE FROM attachments WHERE owner_type='sample' AND owner_id=?",
                    (oid,))
                for a in snap.get("attachments") or []:
                    self.link_attachment("sample", oid, a.get("path") or "",
                                         kind=a.get("kind") or "其他",
                                         title=a.get("title") or "")
        else:
            if self.reaction(oid) is None:
                f = dict(fields)
                f.pop("created", None)
                cid = f.get("collection_id")
                if cid is not None and self.one(
                        "SELECT id FROM collections WHERE id=?", (cid,)) is None:
                    cid = None
                f["collection_id"] = self._coll_or_default(cid)
                f["created"] = now()
                cols = ["id"] + list(f)
                marks = ", ".join("?" * len(cols))
                self.run(f"INSERT INTO reactions({', '.join(cols)}) VALUES ({marks})",
                         tuple([oid] + list(f.values())))
            else:
                self.update_reaction(oid, **fields)
            for c in self.components(oid):
                self.delete_component(c["id"])
            for c in snap.get("components", []):
                # 只取真实列；兼容旧快照（components() 联表后带的 s_* 字段不要写入）。
                # 字段清单统一取 reaction_roles.COMPONENT_COPY_FIELDS，避免恢复时
                # 漏掉 functions / is_desired_product / impurity_class 等新增列。
                kw = {k: c.get(k) for k in reaction_roles.COMPONENT_COPY_FIELDS
                      if k in c}
                kw.setdefault("role", "反应物")
                if "is_desired_product" not in kw:
                    # 旧快照没有该列：沿用迁移口径，把旧「产物」行视为目标产物
                    kw["is_desired_product"] = 1 if kw["role"] == "产物" else 0
                self.add_component(oid, **kw)
            self.clear_blocks("reaction", oid)
            for b in snap.get("blocks", []):
                self.add_block("reaction", oid, kind=b.get("kind", "text"),
                               content=b.get("content", "{}"),
                               position=b.get("position", 0),
                               created=b.get("created") or None,
                               updated=b.get("updated") or None)
            self.conn.execute(
                "DELETE FROM drawings WHERE owner_type='reaction' AND owner_id=?",
                (oid,))
            for d in snap.get("drawings", []):
                self.add_drawing("reaction", oid, title=d.get("title", ""),
                                kind=d.get("kind", "structure"),
                                data=d.get("data", ""), smiles=d.get("smiles", ""),
                                ket=d.get("ket", ""), svg=d.get("svg", ""),
                                png=d.get("png", ""))
            if "attachments" in snap:
                self.conn.execute(
                    "DELETE FROM attachments WHERE owner_type='reaction' AND owner_id=?",
                    (oid,))
                for a in snap.get("attachments") or []:
                    self.link_attachment("reaction", oid, a.get("path") or "",
                                         kind=a.get("kind") or "其他",
                                         title=a.get("title") or "")
        return True

    def backup_to(self, dst: str) -> str:
        """整库快照，用于备份。用 SQLite backup API 做一致性快照（2026-12-18 审查修复：
        不再直接 copy2 文件——有写一半/WAL 时可能拷到不一致状态）。"""
        self.conn.commit()
        os.makedirs(os.path.dirname(os.path.abspath(dst)), exist_ok=True)
        target = sqlite3.connect(dst)
        try:
            self.conn.backup(target)
            target.commit()
        finally:
            target.close()
        return dst
