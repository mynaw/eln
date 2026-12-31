# -*- coding: utf-8 -*-
"""写操作的唯一入口：全部委托给 22_ELN 的 store.Store。

这样「定稿锁、附件三级目录、笔记块排序、集合兜底」这些语义与旧版完全一致，
不会出现两个程序各写一套、互相把数据写歪的情况。
"""
from __future__ import annotations

import sys
import sqlite3
import threading
import time
from contextlib import contextmanager
from pathlib import Path

from fastapi import HTTPException

from .config import db_path, src_path

# 同一进程内串行化写操作；SQLite 自身也有锁，这里只是避免无谓的 busy 重试
_WRITE_LOCK = threading.Lock()
_LOCK_TIMEOUT = 45.0          # 秒；等不到就报错，绝不无限挂住
_STATE = threading.local()    # 记录本线程已打开的 Store，供嵌套调用复用

# open_store() 的嵌套是允许的（同一线程复用同一连接）；跨线程永远排队。
# 之前 print 接口在 with 里又调 open_store()，不可重入锁直接把自己锁死 —— 见 _ACTIVE。


class AttemptLimiter:
    """轻量进程内失败限流：按 key 计连续失败，窗口内超过上限返回等待秒数。

    用于「已登录后的敏感口令校验」（删库确认、归档密码解锁/修改、改登录密码）。
    登录接口自身另有按用户名+IP 的限流，不复用本类。成功校验后调用 clear()。
    """
    def __init__(self, max_attempts: int = 5, window: float = 60.0,
                 max_keys: int = 2048):
        self.max_attempts = max(1, int(max_attempts))
        self.window = float(window)
        self.max_keys = int(max_keys)
        self._lock = threading.Lock()
        self._items: dict[str, tuple[int, float]] = {}

    def _prune(self, now: float) -> None:
        for k in [k for k, (_c, ts) in self._items.items() if now - ts >= self.window]:
            self._items.pop(k, None)
        if len(self._items) > self.max_keys:
            overflow = len(self._items) - self.max_keys
            oldest = sorted(self._items.items(), key=lambda kv: kv[1][1])[:overflow]
            for k, _ in oldest:
                self._items.pop(k, None)

    def guard(self, key: str) -> int:
        """占一次尝试：被限流时返回需等待的秒数，否则返回 0（已计数）。"""
        now = time.time()
        with self._lock:
            self._prune(now)
            cnt, ts = self._items.get(key, (0, 0.0))
            if cnt >= self.max_attempts and now - ts < self.window:
                return int(self.window - (now - ts)) + 1
            self._items[key] = (cnt + 1 if now - ts < self.window else 1, now)
            return 0

    def clear(self, key: str) -> None:
        with self._lock:
            self._items.pop(key, None)


def _mods():
    src = str(src_path())
    if src not in sys.path:
        sys.path.insert(0, src)
    import chem  # noqa: PLC0415
    import store  # noqa: PLC0415

    return store, chem


def src_import(name: str):
    """从 22_ELN 源码目录导入模块（recexport / packexport / stoich 等）。"""
    src = str(src_path())
    if src not in sys.path:
        sys.path.insert(0, src)
    import importlib  # noqa: PLC0415

    return importlib.import_module(name)


def _thread_store(store_mod, path: str, readonly: bool = False):
    """每线程缓存 Store（按库路径分键，多账户切换时不来回重建）。

    Store.__init__ 会 executescript(SCHEMA) + 迁移 + seed，实测 ~575 ms；
    以前每个请求都新建一次，十几路并发就把请求排到 7 秒开外 —— 看起来像卡死。
    sqlite3 连接默认 check_same_thread=True，所以只能按线程缓存（FastAPI 的
    同步端点跑在线程池里，线程是复用的，缓存命中率很高）。
    """
    cache = getattr(_STATE, "cache", None)
    if cache is None:
        cache = {}
        _STATE.cache = cache
    key = (path, bool(readonly))
    st = cache.get(key)
    if st is not None:
        return st
    if len(cache) >= 8:                      # 读写各一份 × 账户来回切也不要无限堆连接
        for old in cache.values():
            try:
                old.close()
            except Exception:                # noqa: BLE001
                pass
        cache.clear()
    st = store_mod.Store(path=path, attach_dir=str(Path(path).parent / "attachments"),
                         readonly=readonly)
    cache[key] = st
    return st


def invalidate_store_cache() -> None:
    """外部换库（还原备份等）后调用，丢掉本线程缓存。"""
    cache = getattr(_STATE, "cache", None)
    if cache:
        for st in cache.values():
            try:
                st.close()
            except Exception:                # noqa: BLE001
                pass
        cache.clear()


@contextmanager
def open_store(write: bool = True):
    """打开 Store。write=False 时只读，不抢全局写锁。

    三条硬规矩：
    1. **同线程嵌套复用同一个连接**：内层不再抢锁，避免自死锁
       （不可重入的 threading.Lock 在 with 里再 with 就是永久挂起）。
    2. **等待上限 45 秒**：真出现异常占用时抛 503 并写日志，而不是让请求永远转圈。
    3. **连接按线程复用**：进出不再新建/关闭，省掉每次 0.5 秒的建表开销。

    2026-12-19：读操作（检索/版本/导出 gather 等）传 write=False 跳过写锁，
    不再被写请求串行阻塞。写锁只留给真正的写，缓解局域网并发下的排队。
    """
    store_mod, chem_mod = _mods()
    path = str(db_path())

    active = getattr(_STATE, "nesting", None)
    if active is not None and active[0] == path:
        if write and getattr(active[2], "readonly", False):
            raise HTTPException(500, "只读数据库上下文内不能执行写操作")
        active[1] += 1
        try:
            from .logging_setup import logger

            logger().warning("open_store() 嵌套调用：复用当前连接（调用方应改为传 st 进来）")
            yield active[2], chem_mod
        finally:
            active[1] -= 1
        return

    if write and not _WRITE_LOCK.acquire(timeout=_LOCK_TIMEOUT):
        from .logging_setup import logger

        logger().error("等待数据库写锁超过 %s 秒，返回 503（可能存在未释放的会话）", _LOCK_TIMEOUT)
        raise HTTPException(503, "数据库正忙，请稍后重试")
    started = time.perf_counter()
    try:
        st = _thread_store(store_mod, path, readonly=not write)
        _STATE.nesting = [path, 1, st]
        try:
            yield st, chem_mod
        except BaseException:
            # 连接现在会复用，失败时若不回滚，未提交的事务会一直占着库，
            # 后面同线程的写入就全变 SQLITE_BUSY 了
            if not st.readonly:
                try:
                    st.conn.rollback()
                except Exception:            # noqa: BLE001
                    pass
            raise
        finally:
            _STATE.nesting = None
    finally:
        held = time.perf_counter() - started
        if write:
            _WRITE_LOCK.release()
        if held > 3.0:                       # 锁内跑重型操作会拖慢所有请求，留个痕迹
            from .logging_setup import logger

            # 只读上下文不抢写锁，别误报「写锁被占用」——实际是调用方在上下文
            # 里跑了重型操作（导出 gather / 排版），记录真实场景便于排查。
            what = "写锁占用" if write else "只读会话占用"
            logger().warning("%s %.1f 秒，检查是否有排版/导出在上下文内执行", what, held)


def signed_status(st, kind: str, oid: int) -> bool:
    """记录最新签名是否仍有效（status='signed'）。

    旧库没有签名表时按未签名处理；其他数据库错误必须失败关闭，
    不能把「无法确认签名状态」当成「未签名」放行写入。
    """
    try:
        row = st.one(
            "SELECT status FROM record_signatures WHERE owner_type=? AND owner_id=?"
            " ORDER BY id DESC LIMIT 1", (kind, oid))
    except sqlite3.Error as exc:
        if "no such table" in str(exc).lower():
            return False
        from .logging_setup import logger

        logger().exception("查询签名状态失败 %s/%s", kind, oid)
        raise HTTPException(500, "无法确认记录的签名状态，已拒绝写入") from exc
    except OverflowError as exc:
        # 超大整数无法绑定 SQLite：这是请求数值越界，不是数据库/签名异常。
        raise HTTPException(422, "记录编号超出可处理范围") from exc
    except Exception as exc:                # noqa: BLE001
        from .logging_setup import logger

        logger().exception("查询签名状态失败 %s/%s", kind, oid)
        raise HTTPException(500, "无法确认记录的签名状态，已拒绝写入") from exc
    return bool(row and row["status"] == "signed")


def guard_unlocked(st, kind: str, oid: int):
    """已定稿、带有效签名或所在库（含继承链）已锁定的记录一律拒绝写入。"""
    if signed_status(st, kind, oid):
        raise HTTPException(423, "该记录已签名归档，需先用归档密码解锁再改")
    if st.is_locked(kind, oid):
        raise HTTPException(423, "该记录已定稿，先解锁再改")
    if record_collection_locked(st, kind, oid):
        raise HTTPException(423, "该库已锁定，请先解锁本库再修改记录")


def record_collection_locked(st, kind: str, oid: int) -> bool:
    """记录所属库或其任一祖先是否处于库级锁定。

    子库入口虽然已关闭，但旧库/旧备份可能带着 parent_id；这里保留祖先链判断，
    与库级锁定的原始“含子库”语义兼容。
    """
    table = "samples" if kind == "sample" else "reactions"
    row = st.one(f"SELECT collection_id FROM {table} WHERE id=?", (oid,))
    cid = row["collection_id"] if row else None
    seen: set[int] = set()
    while cid is not None and cid not in seen:
        seen.add(cid)
        col = st.one("SELECT locked, parent_id FROM collections WHERE id=?", (cid,))
        if col is None:
            return False
        if col["locked"]:
            return True
        cid = col["parent_id"]
    return False


def require_owner(st, kind: str, oid: int) -> None:
    """写子表（笔记块/绘制/附件）前确认归属记录确实存在，避免产生孤儿。"""
    table = "samples" if kind == "sample" else "reactions"
    if st.one(f"SELECT id FROM {table} WHERE id=?", (oid,)) is None:
        raise HTTPException(404, "归属记录不存在")


def purge_deleted_meta(st, kind: str, oid: int) -> None:
    """删除记录时一起清掉历史快照/签名，避免删掉的记录还能被旧快照“复活”。"""
    st.conn.execute("DELETE FROM record_versions WHERE owner_type=? AND owner_id=?",
                    (kind, oid))
    try:
        st.conn.execute("DELETE FROM record_signatures WHERE owner_type=? AND owner_id=?",
                        (kind, oid))
    except sqlite3.OperationalError:
        pass                                      # 老库还没有签名表


# 结构输入上限：SMILES 过长时 RDKit 解析近似平方级变慢（实测 2000 个 C 约 39 秒），
# 必须在进入写锁前就拒绝；真实库现有 SMILES 最长 73 字符，500 字符留足余量。
# molfile（V2000/V3000）按文本长度给更宽松的上限（真实库现有最长约 2.4K）。
STRUCTURE_SMILES_MAX = 500
STRUCTURE_MOLFILE_MAX = 500_000


def structure_fields(chem_mod, text: str) -> dict:
    """SMILES / molfile → smiles、molfile、formula、mw；解析失败抛 400。"""
    text = text or ""
    if not text.strip():
        return {"smiles": "", "molfile": None, "formula": "", "mw": None}

    is_molfile = ("\n" in text and
                  ("V2000" in text or "V3000" in text or "M  END" in text))
    if is_molfile:
        if len(text) > STRUCTURE_MOLFILE_MAX:
            raise HTTPException(
                400, f"结构文件过大（上限 {STRUCTURE_MOLFILE_MAX} 字符）")
    elif len(text.strip()) > STRUCTURE_SMILES_MAX:
        raise HTTPException(
            400, f"SMILES 过长（上限 {STRUCTURE_SMILES_MAX} 字符）")

    # Ketcher(Indigo) 的 molfile 首行标题是空行，chem.load 会 strip 掉首行导致
    # 行号错位、解析失败。这里补一个标题行，其余原样交给它。
    if ("V2000" in text or "V3000" in text) and text.startswith(("\n", "\r")):
        text = "Ketcher" + text

    info = chem_mod.analyze(text)
    if "error" in info:
        raise HTTPException(400, info["error"])
    return {
        "smiles": info["smiles"],
        "molfile": info["molfile"],
        "formula": info["formula"],
        "mw": info["mw"],
        "inchikey": inchikey_from(info["smiles"], info["molfile"]),
    }


def inchikey_from(smiles: str | None = None, molfile: str | None = None) -> str | None:
    """由 SMILES / molfile 计算 InChIKey；解析失败返回 None（不阻塞保存）。"""
    try:
        from rdkit import Chem
        mol = Chem.MolFromSmiles(smiles) if smiles else None
        if mol is None and molfile:
            mol = Chem.MolFromMolBlock(molfile, removeHs=False)
        return Chem.MolToInchiKey(mol) if mol is not None else None
    except Exception:                               # noqa: BLE001
        return None
