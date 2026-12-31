# -*- coding: utf-8 -*-
"""Store 的域Mixin：由 store.py 按职责拆分，方法体保持一致。"""
from __future__ import annotations

from store_schema import ORPHAN


class StoreCollectionsMixin:
    def collections(self):
        return self.q("SELECT * FROM collections ORDER BY parent_id, name")

    def default_collection_id(self, kind: str = "reaction") -> int:
        """返回指定类型（reaction/sample）的默认库 id；无则补建。"""
        row = self.one("SELECT id FROM collections WHERE kind=? AND is_default=1 ORDER BY id LIMIT 1",
                       (kind,))
        if row:
            return row["id"]
        return self.run(
            "INSERT INTO collections(name, parent_id, kind, is_default) VALUES (?,NULL,?,1)",
            ("默认库", kind))

    def _coll_or_default(self, cid, kind: str = "reaction"):
        """把「没选库 / 虚拟节点」归一到对应类型的默认库。"""
        if cid in (None, "", ORPHAN):
            return self.default_collection_id(kind)
        return cid

    def orphan_counts(self) -> tuple[int, int]:
        """返回 (NULL 样品数, NULL 反应数)。"""
        ns = self.one("SELECT COUNT(*) AS n FROM samples WHERE collection_id IS NULL")["n"]
        nr = self.one("SELECT COUNT(*) AS n FROM reactions WHERE collection_id IS NULL")["n"]
        return ns, nr

    def reassign_orphans(self) -> tuple[int, int]:
        """保险网：把残留的 NULL 归属条目分别归到对应默认库。"""
        ns = self.conn.execute(
            "UPDATE samples SET collection_id=? WHERE collection_id IS NULL",
            (self.default_collection_id("sample"),)).rowcount
        nr = self.conn.execute(
            "UPDATE reactions SET collection_id=? WHERE collection_id IS NULL",
            (self.default_collection_id("reaction"),)).rowcount
        self.conn.commit()
        return ns, nr

    def add_collection(self, name: str, parent_id=None, kind: str = "reaction",
                       is_default: int = 0) -> int:
        return self.run(
            "INSERT INTO collections(name, parent_id, kind, is_default) VALUES (?,?,?,?)",
            (name, parent_id, kind, is_default))

    def rename_collection(self, cid: int, name: str):
        self.run("UPDATE collections SET name=? WHERE id=?", (name, cid))

    def delete_collection(self, cid: int):
        """删除集合，但绝不产生孤儿。

        原始外键是 `ON DELETE SET NULL` / `ON DELETE CASCADE`：直接删会把名下
        条目置空、把子集合一起删掉。这里在删之前先把条目改挂默认集合、把子集合
        上提，从根上消除「删集合 → 记录消失」这种假丢失。删的是默认集合本身时，
        先造一个替代默认再挪。
        """
        row = self.one("SELECT kind FROM collections WHERE id=?", (cid,))
        kind = row["kind"] if row and row["kind"] in ("sample", "reaction") else "reaction"
        default = self.default_collection_id(kind)
        if cid == default:
            alt = self.one("SELECT id FROM collections WHERE id<>? ORDER BY id LIMIT 1",
                           (cid,))
            if alt is None:
                alt = self.run(
                    "INSERT INTO collections(name, parent_id, kind, is_default) "
                    "VALUES (?,NULL,?,0)", ("新建库", kind))
            default = alt
        self.run(f"UPDATE {'samples' if kind == 'sample' else 'reactions'} "
                 "SET collection_id=? WHERE collection_id=?", (default, cid))
        self.run("UPDATE collections SET parent_id=? WHERE parent_id=?",
                 (default, cid))
        self.run("DELETE FROM collections WHERE id=?", (cid,))

    # ------------------------------------------------------------ 样品
