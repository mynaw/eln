# -*- coding: utf-8 -*-
"""Store 的域Mixin：由 store.py 按职责拆分，方法体保持一致。"""
from __future__ import annotations

from store_schema import now


class StoreBlocksMixin:
    def drawings(self, owner_type: str, owner_id: int):
        return self.q("""SELECT * FROM drawings WHERE owner_type=? AND owner_id=?
                         ORDER BY id DESC""", (owner_type, owner_id))

    def drawing(self, did: int):
        return self.one("SELECT * FROM drawings WHERE id=?", (did,))

    def add_drawing(self, owner_type: str, owner_id: int, title="",
                    kind="structure", data="", smiles="", ket="", svg="", png="") -> int:
        return self.run("""INSERT INTO drawings
                           (owner_type, owner_id, title, kind, data, smiles, ket, svg, png, created, updated)
                           VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                        (owner_type, owner_id, title, kind, data, smiles, ket, svg, png,
                         now(), now()))

    def update_drawing(self, did: int, **kw):
        kw["updated"] = now()
        sets = ", ".join(f"{k}=?" for k in kw)
        self.run(f"UPDATE drawings SET {sets} WHERE id=?", tuple(kw.values()) + (did,))

    def delete_drawing(self, did: int):
        self.run("DELETE FROM drawings WHERE id=?", (did,))

    # ------------------------------------------------------------ 实验笔记
    def blocks(self, owner_type: str, owner_id: int):
        return self.q("""SELECT * FROM blocks WHERE owner_type=? AND owner_id=?
                         ORDER BY position, id""", (owner_type, owner_id))

    def block(self, bid: int):
        return self.one("SELECT * FROM blocks WHERE id=?", (bid,))

    def block_counts(self, owner_type: str, owner_id: int) -> dict:
        rows = self.q("""SELECT kind, COUNT(*) AS n FROM blocks
                         WHERE owner_type=? AND owner_id=? GROUP BY kind""",
                      (owner_type, owner_id))
        return {r["kind"]: r["n"] for r in rows}

    def add_block(self, owner_type: str, owner_id: int, kind: str = "text",
                  content: str = "{}", position=None,
                  created: str | None = None, updated: str | None = None) -> int:
        if position is None:
            row = self.one("""SELECT MAX(position) AS p FROM blocks
                              WHERE owner_type=? AND owner_id=?""",
                           (owner_type, owner_id))
            position = 0 if row is None or row["p"] is None else int(row["p"]) + 1
        ts = now()
        return self.run("""INSERT INTO blocks
                           (owner_type, owner_id, kind, content, position, created, updated)
                           VALUES (?,?,?,?,?,?,?)""",
                        (owner_type, owner_id, kind, content, position,
                         created or ts, updated or ts))

    def update_block(self, bid: int, content=None, kind=None):
        sets, args = ["updated=?"], [now()]
        if content is not None:
            sets.append("content=?")
            args.append(content)
        if kind is not None:
            sets.append("kind=?")
            args.append(kind)
        args.append(bid)
        self.run(f"UPDATE blocks SET {', '.join(sets)} WHERE id=?", tuple(args))

    def move_block(self, bid: int, delta: int) -> bool:
        """和上/下一块换位置。到头返回 False。"""
        b = self.block(bid)
        if b is None:
            return False
        rows = self.blocks(b["owner_type"], b["owner_id"])
        ids = [r["id"] for r in rows]
        i = ids.index(bid)
        j = i + delta
        if not (0 <= j < len(ids)):
            return False
        ids[i], ids[j] = ids[j], ids[i]
        for pos, bid2 in enumerate(ids):
            # 用 run() 而非裸 conn.commit()：尊重外层 transaction()，避免在事务中途提交
            self.run("UPDATE blocks SET position=? WHERE id=?", (pos, bid2))
        return True

    def duplicate_block(self, bid: int) -> int | None:
        b = self.block(bid)
        if b is None:
            return None
        self._open_slot(b["owner_type"], b["owner_id"], int(b["position"]) + 1)
        return self.run("""INSERT INTO blocks
                           (owner_type, owner_id, kind, content, position, created, updated)
                           VALUES (?,?,?,?,?,?,?)""",
                        (b["owner_type"], b["owner_id"], b["kind"], b["content"],
                         int(b["position"]) + 1, now(), now()))

    def _open_slot(self, owner_type: str, owner_id: int, at: int):
        """把 at 及之后的块整体下移一格，给新块腾位置。"""
        # 用 run() 而非裸 conn.commit()：尊重外层 transaction()
        self.run("""UPDATE blocks SET position = position + 1
                             WHERE owner_type=? AND owner_id=? AND position >= ?""",
                 (owner_type, owner_id, at))

    def delete_block(self, bid: int):
        self.run("DELETE FROM blocks WHERE id=?", (bid,))

    def clear_blocks(self, owner_type: str, owner_id: int):
        self.run("DELETE FROM blocks WHERE owner_type=? AND owner_id=?",
                 (owner_type, owner_id))

    # ------------------------------------------------------------ 杂项
