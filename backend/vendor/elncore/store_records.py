# -*- coding: utf-8 -*-
"""Store 的域Mixin：由 store.py 按职责拆分，方法体保持一致。"""
from __future__ import annotations

from store_schema import ORPHAN, now


class StoreRecordsMixin:
    def samples(self, collection_id=None, keyword="", order="id DESC"):
        # 兼容旧调用保留 collection_id 参数；API 层按药剂库筛选直接查 SQL
        sql = "SELECT * FROM samples WHERE 1=1"
        args: list = []
        if keyword:
            hit_ids = []
            if getattr(self, "fts", False):
                hit_ids = self._match_ids("fts_samples", keyword)
                for i in self._match_blocks("sample", keyword):
                    if i not in hit_ids:
                        hit_ids.append(i)
            if hit_ids:
                sql += f" AND id IN ({','.join('?' * len(hit_ids))})"
                args += hit_ids
            else:
                k = f"%{keyword}%"
                sql += (" AND (name LIKE ? OR code LIKE ? OR cas LIKE ?"
                        " OR formula LIKE ? OR note LIKE ? OR smiles LIKE ?"
                        " OR id IN (SELECT owner_id FROM blocks"
                        "           WHERE owner_type='sample' AND content LIKE ?))")
                args += [k] * 7
        sql += f" ORDER BY {order}"
        return self.q(sql, args)

    def sample(self, sid: int):
        return self.one("SELECT * FROM samples WHERE id=?", (sid,))

    def add_sample(self, **kw) -> int:
        kw["collection_id"] = self._coll_or_default(kw.get("collection_id"), "sample")
        kw.setdefault("created", now())
        kw["updated"] = now()
        cols = ", ".join(kw)
        marks = ", ".join("?" * len(kw))
        return self.run(f"INSERT INTO samples({cols}) VALUES ({marks})", tuple(kw.values()))

    def update_sample(self, sid: int, **kw):
        if "collection_id" in kw:
            kw["collection_id"] = self._coll_or_default(kw["collection_id"], "sample")
        kw["updated"] = now()
        sets = ", ".join(f"{k}=?" for k in kw)
        self.run(f"UPDATE samples SET {sets} WHERE id=?", tuple(kw.values()) + (sid,))

    def delete_sample(self, sid: int):
        self.run("DELETE FROM samples WHERE id=?", (sid,))
        self.run("DELETE FROM attachments WHERE owner_type='sample' AND owner_id=?", (sid,))
        self.run("DELETE FROM drawings WHERE owner_type='sample' AND owner_id=?", (sid,))
        self.run("DELETE FROM blocks WHERE owner_type='sample' AND owner_id=?", (sid,))

    def all_molfiles(self):
        """结构检索用：把带结构的样品全捞出来。"""
        return self.q("SELECT id, name, code, molfile FROM samples WHERE molfile IS NOT NULL")

    # ------------------------------------------------------------ 反应
    def reactions(self, collection_id=None, keyword="", order="id DESC"):
        sql = "SELECT * FROM reactions WHERE 1=1"
        args: list = []
        if collection_id == ORPHAN:
            sql += " AND collection_id IS NULL"
        elif collection_id:
            sql += " AND collection_id=?"
            args.append(collection_id)
        if keyword:
            hit_ids = []
            if getattr(self, "fts", False):
                hit_ids = self._match_ids("fts_reactions", keyword)
                for i in self._match_blocks("reaction", keyword):
                    if i not in hit_ids:
                        hit_ids.append(i)
            if hit_ids:
                sql += f" AND id IN ({','.join('?' * len(hit_ids))})"
                args += hit_ids
            else:
                k = f"%{keyword}%"
                sql += (" AND (title LIKE ? OR code LIKE ? OR procedure LIKE ?"
                        " OR conditions LIKE ?"
                        " OR id IN (SELECT owner_id FROM blocks"
                        "           WHERE owner_type='reaction' AND content LIKE ?))")
                args += [k] * 5
        sql += f" ORDER BY {order}"
        return self.q(sql, args)

    def reaction(self, rid: int):
        return self.one("SELECT * FROM reactions WHERE id=?", (rid,))

    def reaction_ids_by_samples(self, ids) -> set[int]:
        """结构检索命中一批样品后，找出「组成里用到它们」的反应。

        样品 id 和反应 id 是两套编号，不能直接拿命中集合去过滤反应列表。
        """
        ids = list(ids)
        if not ids:
            return set()
        marks = ", ".join("?" * len(ids))
        rows = self.q(f"""SELECT DISTINCT c.reaction_id FROM reaction_components c
                          WHERE c.sample_id IN ({marks})""", ids)
        return {r["reaction_id"] for r in rows}

    def add_reaction(self, **kw) -> int:
        kw["collection_id"] = self._coll_or_default(kw.get("collection_id"))
        kw.setdefault("created", now())
        kw["updated"] = now()
        cols = ", ".join(kw)
        marks = ", ".join("?" * len(kw))
        return self.run(f"INSERT INTO reactions({cols}) VALUES ({marks})", tuple(kw.values()))

    def update_reaction(self, rid: int, **kw):
        if "collection_id" in kw:
            kw["collection_id"] = self._coll_or_default(kw["collection_id"])
        kw["updated"] = now()
        sets = ", ".join(f"{k}=?" for k in kw)
        self.run(f"UPDATE reactions SET {sets} WHERE id=?", tuple(kw.values()) + (rid,))

    def delete_reaction(self, rid: int):
        self.run("DELETE FROM reactions WHERE id=?", (rid,))
        self.run("DELETE FROM attachments WHERE owner_type='reaction' AND owner_id=?", (rid,))
        self.run("DELETE FROM drawings WHERE owner_type='reaction' AND owner_id=?", (rid,))
        self.run("DELETE FROM blocks WHERE owner_type='reaction' AND owner_id=?", (rid,))

    # ------------------------------------------------------------ 定稿锁定
    @staticmethod
    def _lock_table(owner_type: str) -> str:
        return "samples" if owner_type == "sample" else "reactions"

    def is_locked(self, owner_type: str, oid: int) -> bool:
        row = self.one(f"SELECT locked FROM {self._lock_table(owner_type)} WHERE id=?",
                       (oid,))
        return bool(row and row["locked"])

    def locked_at(self, owner_type: str, oid: int) -> str:
        row = self.one(f"SELECT locked_at FROM {self._lock_table(owner_type)} WHERE id=?",
                       (oid,))
        return (row["locked_at"] or "") if row else ""

    def set_locked(self, owner_type: str, oid: int, locked: bool):
        self.run(f"UPDATE {self._lock_table(owner_type)} "
                 f"SET locked=?, locked_at=? WHERE id=?",
                 (1 if locked else 0, now() if locked else None, oid))

    def components(self, rid: int):
        # 产物/中间体/副产物排最后、收率行最末：详情 / 打印 / PDF / DOCX / Markdown / .eln
        # 都从这里取数，保证顺序一致（见 2026-12-26 审查 P3、2026-12-29 角色分类）。
        return self.q("""SELECT c.*, s.name AS s_name, s.formula AS s_formula,
                                s.mw AS s_mw, s.smiles AS s_smiles
                         FROM reaction_components c
                         LEFT JOIN samples s ON s.id = c.sample_id
                         WHERE c.reaction_id=?
                         ORDER BY CASE WHEN c.role = '收率' THEN 2
                                       WHEN c.role IN ('产物','中间体','副产物','副作用产物') THEN 1
                                       ELSE 0 END,
                                  c.id""", (rid,))

    def add_component(self, rid: int, **kw) -> int:
        kw["reaction_id"] = rid
        cols = ", ".join(kw)
        marks = ", ".join("?" * len(kw))
        return self.run(f"INSERT INTO reaction_components({cols}) VALUES ({marks})",
                        tuple(kw.values()))

    def update_component(self, cid: int, **kw):
        """就地改一条组成（角色 / 当量 / 用量 / 单位 / 手写名）。"""
        if not kw:
            return
        sets = ", ".join(f"{k}=?" for k in kw)
        self.run(f"UPDATE reaction_components SET {sets} WHERE id=?",
                 tuple(kw.values()) + (cid,))

    def delete_component(self, cid: int):
        self.run("DELETE FROM reaction_components WHERE id=?", (cid,))

    # ------------------------------------------------------------ 附件
