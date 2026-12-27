# -*- coding: utf-8 -*-
"""Store 的域Mixin：由 store.py 按职责拆分，方法体保持一致。"""
from __future__ import annotations

from store_schema import UNFILED, _PATH_LIMIT, _norm_fs_path, safe_seg
import os
import shutil
import stat


def _is_within(base: str, candidate: str) -> bool:
    """真实路径是否仍在 base 内（解析符号链接/联接点，忽略 Windows 大小写）。"""
    try:
        b = os.path.normcase(os.path.realpath(base))
        c = os.path.normcase(os.path.realpath(candidate))
        return os.path.commonpath([b, c]) == b
    except (OSError, ValueError):
        return False


def _invalid_attachment_path(attach: str) -> str:
    """越界/非法路径的安全占位（位于附件根内且默认不存在，不会泄露外部文件）。"""
    return os.path.join(attach, "__invalid_attachment_path__")


class StoreAttachmentsMixin:
    def resolve_attachment_path(self, raw) -> str:
        """DB 中的附件路径 → 当前 attach_dir 下真实可读的绝对路径。

        新数据存相对路径；旧数据是绝对路径，既支持原样可读，也支持从
        ``.../attachments/<尾段>`` 映射到当前数据目录（迁移/恢复后）。
        """
        raw = str(raw or "").strip()
        if not raw:
            return ""
        attach = os.path.abspath(self.attach_dir)
        invalid = _invalid_attachment_path(attach)
        if not os.path.isabs(raw):
            cand = os.path.normpath(
                os.path.join(attach, raw.replace("/", os.sep)))
            return cand if _is_within(attach, cand) else invalid
        try:
            rel = os.path.relpath(os.path.abspath(raw), attach)
        except ValueError:
            rel = ".."
        # 先做纯字符串相对性判断；只有看起来在根内时才 realpath（避免对
        # 外部 UNC 绝对路径做网络 I/O）。
        if rel and not rel.startswith("..") and _is_within(attach, raw):
            return os.path.abspath(raw)
        parts = raw.replace("\\", "/").split("/")
        low = [p.lower() for p in parts]
        idxs = [i for i, p in enumerate(low) if p == "attachments"]
        missing = None
        if idxs and idxs[-1] + 1 < len(parts):
            tail = [p for p in parts[idxs[-1] + 1:] if p]
            if tail:
                cand = os.path.normpath(os.path.join(attach, *tail))
                if _is_within(attach, cand):
                    if os.path.isfile(cand):
                        return cand
                    # 兼容旧库：路径映射到当前附件根后文件暂时缺失，仍返回
                    # 根内候选路径供调用方判断 exists，而不是原外部路径。
                    missing = cand
        # 旧数据只剩文件名时，仅在当前附件根内找同名文件。
        cand = os.path.join(attach, os.path.basename(raw.replace("\\", "/")))
        if _is_within(attach, cand) and os.path.isfile(cand):
            return cand
        return missing or invalid

    def _collection_chain(self, coll_id) -> list:
        """根 → 当前集合的目录名列表。防环、限深 6 级，够用又不会把路径搞爆。"""
        out, seen, cid = [], set(), coll_id
        while cid and cid not in seen and len(out) < 6:
            seen.add(cid)
            row = self.one("SELECT id, name, parent_id FROM collections WHERE id=?", (cid,))
            if row is None:
                break
            out.append(f"{safe_seg(row['name'], '集合', 32)}_c{row['id']}")
            cid = row["parent_id"]
        return list(reversed(out))

    def attach_subdir(self, owner_type: str, owner_id: int) -> list:
        """这条记录的附件该落在 attachments/ 下的哪几级目录（列表，逐级创建）。"""
        table = "samples" if owner_type == "sample" else "reactions"
        row = self.one(f"SELECT * FROM {table} WHERE id=?", (owner_id,))
        segs = self._collection_chain(row["collection_id"]) if row is not None else []
        if not segs:
            segs = [UNFILED]
        if owner_type == "sample":
            nm = (row["code"] or row["name"]) if row is not None else None
            segs.append(f"样品_S{owner_id}_{safe_seg(nm, '样品', 36)}")
        else:
            nm = (row["code"] or row["title"]) if row is not None else None
            segs.append(f"反应_R{owner_id}_{safe_seg(nm, '反应', 36)}")
        return segs

    def _attach_dst(self, owner_type: str, owner_id: int, base: str) -> str:
        """目标绝对路径（已按路径总长压缩文件名，不保证不重名）。"""
        folder = os.path.join(self.attach_dir, *self.attach_subdir(owner_type, owner_id))
        stem, ext = os.path.splitext(base)
        room = _PATH_LIMIT - len(folder) - 1
        if len(base) > room > 0:
            base = stem[:max(1, room - len(ext))] + ext
        return os.path.join(folder, base)

    def attachments(self, owner_type: str, owner_id: int):
        return self.q("""SELECT * FROM attachments
                         WHERE owner_type=? AND owner_id=? ORDER BY id""",
                      (owner_type, owner_id))

    def import_attachment(self, owner_type: str, owner_id: int, src_path: str,
                          kind="其他", title=None) -> int:
        """把文件复制到「集合/反应（或样品）/」下，数据库只记路径。"""
        base = os.path.basename(src_path)
        dst = self._attach_dst(owner_type, owner_id, base)
        folder = os.path.dirname(dst)
        try:
            os.makedirs(folder, exist_ok=True)
        except OSError:
            folder = self.attach_dir
            os.makedirs(folder, exist_ok=True)
            dst = os.path.join(folder, base)
        stem, ext = os.path.splitext(os.path.basename(dst))
        n = 1
        while os.path.exists(dst):
            dst = os.path.join(folder, f"{stem}_{n}{ext}")
            n += 1
        try:
            shutil.copy2(src_path, dst)
        except Exception as exc:
            # 2026-12-18 审查修复：复制失败必须报错回滚，绝不能把临时路径写进库
            # （调用方随后会删临时目录，会留下"登记了但文件不存在"的坏记录）
            try:
                if os.path.exists(dst):
                    os.remove(dst)
            except OSError:
                pass
            raise OSError(f"附件复制失败：{exc}") from exc
        # 存相对 attachments 根目录的路径：数据目录整体搬家/恢复后仍可读。
        rel = os.path.relpath(dst, self.attach_dir).replace("\\", "/")
        if rel.startswith(".."):
            rel = os.path.basename(dst)
        return self.run("""INSERT INTO attachments(owner_type, owner_id, kind, title, path)
                           VALUES (?,?,?,?,?)""",
                        (owner_type, owner_id, kind, title or base, rel))

    def link_attachment(self, owner_type: str, owner_id: int, path: str,
                        kind="其他", title=None) -> int:
        return self.run("""INSERT INTO attachments(owner_type, owner_id, kind, title, path)
                           VALUES (?,?,?,?,?)""",
                        (owner_type, owner_id, kind, title or os.path.basename(path), path))

    def delete_attachment(self, aid: int):
        """只删登记，不删磁盘文件；顺手收掉因此变空的反应/集合目录。

        磁盘文件保留是刻意的：误删记录还能从 attachments/ 里找回原文件。
        想释放磁盘空间用 orphan_attachment_files() 扫 + 清理（见下）。
        """
        row = self.one("SELECT * FROM attachments WHERE id=?", (aid,))
        self.run("DELETE FROM attachments WHERE id=?", (aid,))
        if row is None or not row["path"]:
            return
        resolved = self.resolve_attachment_path(row["path"])
        base = os.path.normcase(os.path.abspath(self.attach_dir))
        folder = os.path.normcase(os.path.dirname(os.path.abspath(resolved)))
        for _ in range(2):
            if folder == base or not folder.startswith(base + os.sep):
                break
            try:
                os.rmdir(folder)            # 非空会抛 OSError，正好留着
            except OSError:
                break
            folder = os.path.dirname(folder)

    def orphan_attachment_files(self) -> list[str]:
        """扫描 attachments/ 磁盘上「没有对应 attachments 表登记」的孤儿文件。

        只读，返回绝对路径列表（按大小降序）。不删除任何东西——
        删除记录时物理文件刻意保留，误删还能找回；清理由调用方显式确认后执行。
        """
        base = os.path.abspath(self.attach_dir)
        if not os.path.isdir(base):
            return []
        base_norm = _norm_fs_path(base)
        registered = set()
        for r in self.q("SELECT path FROM attachments WHERE path IS NOT NULL"):
            raw = r["path"]
            if not raw:
                continue
            registered.add(_norm_fs_path(self.resolve_attachment_path(raw)))
            if not os.path.isabs(raw):
                # 兼容旧版相对路径：同时按 attachments 根目录解析一次，宁可误保留也不误删
                registered.add(_norm_fs_path(os.path.join(base, raw)))
        orphans: list[str] = []
        for dirpath, _dirnames, filenames in os.walk(base):
            for fn in filenames:
                full = os.path.abspath(os.path.join(dirpath, fn))
                if _norm_fs_path(full) not in registered:
                    orphans.append(full)
        orphans.sort(key=lambda p: os.path.getsize(p) if os.path.exists(p) else 0,
                     reverse=True)
        return orphans

    def _registered_attachment_paths(self, base: str) -> set[str]:
        registered = set()
        for r in self.q("SELECT path FROM attachments WHERE path IS NOT NULL"):
            raw = r["path"]
            if not raw:
                continue
            resolved = self.resolve_attachment_path(raw)
            if resolved:
                registered.add(_norm_fs_path(resolved))
            if not os.path.isabs(raw):
                # 兼容旧版相对路径：同时按 attachments 根目录解析一次，宁可误保留也不误删
                registered.add(_norm_fs_path(os.path.join(base, raw)))
        return registered

    def purge_orphan_files_with_size(self, paths: list[str]) -> tuple[int, int]:
        """删除指定的孤儿文件，返回 ``(实际删除数量, 实际删除字节数)``。

        只允许删 attachments/ 目录内、且确实未被登记的路径，双保险防误删。
        对用户输入的 path 先做纯字符串范围检查，之后才做 realpath/lstat；
        绝不先 getsize，避免 UNC 路径造成 SMB 出站探测。
        """
        base = os.path.abspath(self.attach_dir)
        base_norm = _norm_fs_path(base)
        registered = self._registered_attachment_paths(base)
        removed = 0
        freed = 0
        seen: set[str] = set()
        for p in paths:
            try:
                full = os.path.abspath(str(p))
                full_norm = _norm_fs_path(full)
            except (OSError, ValueError):
                continue
            # 必须严格落在 attachments/ 内（根目录自身不是文件）
            if not full_norm.startswith(base_norm + os.sep):
                continue
            if full_norm in registered or full_norm in seen:
                continue
            seen.add(full_norm)
            if not _is_within(base, full):
                continue
            try:
                st = os.lstat(full)
            except OSError:
                continue
            # 只删目录内普通文件；符号链接/联接点即使字符串在根内也拒绝。
            if not stat.S_ISREG(st.st_mode):
                continue
            try:
                os.remove(full)
            except OSError:
                continue
            removed += 1
            freed += int(st.st_size)
        return removed, freed

    def purge_orphan_files(self, paths: list[str]) -> int:
        """兼容入口：只返回实际删除数量。"""
        return self.purge_orphan_files_with_size(paths)[0]

    # ------------------------------------------------------------ 绘制区
