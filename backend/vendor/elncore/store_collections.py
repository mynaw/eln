# -*- coding: utf-8 -*-
"""Store 的域Mixin：由 store.py 按职责拆分，方法体保持一致。"""
from __future__ import annotations

from store_schema import ORPHAN


class StoreCollectionsMixin:
    def collections(self):
        return self.q("SELECT * FROM collections ORDER BY parent_id, name")

    def default_collection_id(self) -> int:
        """保证存在一个集合并把它当成默认归宿。

        用作「漏归类 / 删集合」时的兜底，确保样品/反应永远不会游离到 NULL。
        """
        row = self.one("SELECT id FROM collections ORDER BY id LIMIT 1")
        if row:
            return row["id"]
        # 极端情况：库里一个集合都没有，先造一个
        return self.run("INSERT INTO collections(name) VALUES (?)", ("我的实验",))

    def _coll_or_default(self, cid):
        """把「没选集合 / 虚拟节点」归一到默认集合。

        写入层是最后一道闸门：界面上的「全部条目」(None) 与「未归类」(ORPHAN)
        都是虚拟节点，没有真实的 collections.id，一旦写进 samples/reactions
        就会变成 collection_id IS NULL 的孤儿记录——条目会从所属集合里消失。
        """
        if cid in (None, "", ORPHAN):
            return self.default_collection_id()
        return cid

    def orphan_counts(self) -> tuple[int, int]:
        """返回 (NULL 样品数, NULL 反应数)。药剂是全局库，样品侧恒为 0。"""
        nr = self.one("SELECT COUNT(*) AS n FROM reactions WHERE collection_id IS NULL")["n"]
        return 0, nr

    def reassign_orphans(self) -> tuple[int, int]:
        """保险网：把残留的 collection_id IS NULL 条目归到默认集合，返回修复数。

        正常情况下写入层已经杜绝 NULL，这里只兜底外部导入 / 手工改库 / 旧库迁移
        可能留下的孤儿，并让自检能校验「绝不丢记录」。
        """
        default = self.default_collection_id()
        c2 = self.conn.execute(
            "UPDATE reactions SET collection_id=? WHERE collection_id IS NULL", (default,))
        n2 = c2.rowcount
        self.conn.commit()
        return 0, n2

    def add_collection(self, name: str, parent_id=None) -> int:
        return self.run("INSERT INTO collections(name, parent_id) VALUES (?,?)",
                        (name, parent_id))

    def rename_collection(self, cid: int, name: str):
        self.run("UPDATE collections SET name=? WHERE id=?", (name, cid))

    def delete_collection(self, cid: int):
        """删除集合，但绝不产生孤儿。

        原始外键是 `ON DELETE SET NULL` / `ON DELETE CASCADE`：直接删会把名下
        条目置空、把子集合一起删掉。这里在删之前先把条目改挂默认集合、把子集合
        上提，从根上消除「删集合 → 记录消失」这种假丢失。删的是默认集合本身时，
        先造一个替代默认再挪。
        """
        default = self.default_collection_id()
        if cid == default:
            alt = self.one("SELECT id FROM collections WHERE id<>? ORDER BY id LIMIT 1",
                           (cid,))
            if alt is None:
                alt = self.run("INSERT INTO collections(name) VALUES (?)", ("我的实验",))
            default = alt
        # 药剂是全局库，不随集合删除而搬迁
        self.run("UPDATE reactions SET collection_id=? WHERE collection_id=?",
                 (default, cid))
        self.run("UPDATE collections SET parent_id=? WHERE parent_id=?",
                 (default, cid))
        self.run("DELETE FROM collections WHERE id=?", (cid,))

    # ------------------------------------------------------------ 样品
