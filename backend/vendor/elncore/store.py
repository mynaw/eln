# -*- coding: utf-8 -*-
"""
数据库层。SQLite 单文件，跟着程序走，拷走就是完整备份。

七张表：
    collections          集合（相当于项目文件夹，可嵌套）
    samples              样品：结构、性质、库存
    reactions            反应：条件、操作、产率
    reaction_components  反应的组成：谁参加、什么角色、几当量
    attachments          附件：谱图、照片、任何文件，只存路径不存内容
    drawings             绘制区：可再编辑的结构式 / 反应式（JSON + SMILES）
    blocks               实验笔记：按顺序排的块（文本 / 步骤 / 化学 / 表格 / 计算）
    meta                 键值对，记一次性标记（比如演示笔记是否已灌过）

设计上刻意不做的：多用户、权限、审计追踪。单机个人用，这些是负担。
"""
from __future__ import annotations

import json
import os
import re
import shutil
import sqlite3
from contextlib import contextmanager
from datetime import datetime

from paths import app_dir
# 模块级符号 re-export（保持 from store import ... 兼容）
from store_schema import (
    HERE, DB_PATH, ATTACH_DIR, ORPHAN, _DATA_DIR, set_data_dir,
    data_root, db_path, attach_dir_path, UNFILED, _PATH_LIMIT,
    _BAD_CHARS, _RESERVED, safe_seg, SCHEMA, ROLES, parse_roles, now,
    _norm_fs_path,
)
from store_migrations import StoreMigrationsMixin
from store_collections import StoreCollectionsMixin
from store_records import StoreRecordsMixin
from store_attachments import StoreAttachmentsMixin
from store_blocks import StoreBlocksMixin
from store_meta import StoreMetaMixin


class Store(
    StoreMigrationsMixin,
    StoreCollectionsMixin,
    StoreRecordsMixin,
    StoreAttachmentsMixin,
    StoreBlocksMixin,
    StoreMetaMixin,
):
    def __init__(self, path: str | None = None, attach_dir: str | None = None,
                 readonly: bool = False):
        # path 省略时按当前登录账户解析；显式传路径（命令行 / 自检）保持旧行为
        self.path = path or db_path()
        self.attach_dir = attach_dir or attach_dir_path()
        self.readonly = bool(readonly)
        if self.readonly and not os.path.isfile(self.path):
            raise FileNotFoundError(f"找不到数据库：{self.path}")
        if not self.readonly:
            os.makedirs(os.path.dirname(os.path.abspath(self.path)), exist_ok=True)
            os.makedirs(self.attach_dir, exist_ok=True)
        self.conn = sqlite3.connect(self.path)
        self.conn.row_factory = sqlite3.Row
        # 2026-12-18：并发写时先等锁（默认 5s），避免直接报 database is locked
        self.conn.execute("PRAGMA busy_timeout=5000")
        if self.readonly:
            # 只读上下文：不建表、不迁移、不灌种子，并在 SQLite 层禁止任何写入
            self.conn.execute("PRAGMA query_only=ON")
            return
        # WAL 让只读连接不阻塞写连接、写也不阻塞读（持久化在库文件头）
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA synchronous=NORMAL")
        self.conn.executescript(SCHEMA)
        self.conn.commit()
        self._migrate()
        self._seed()

    def close(self):
        try:
            self.conn.close()
        except Exception:
            pass

    def q(self, sql: str, args=()):
        return self.conn.execute(sql, args).fetchall()

    def one(self, sql: str, args=()):
        return self.conn.execute(sql, args).fetchone()

    def run(self, sql: str, args=()):
        cur = self.conn.execute(sql, args)
        if not getattr(self, "_in_tx", False):
            self.conn.commit()
        return cur.lastrowid

    @contextmanager
    def transaction(self):
        """多步写事务（2026-12-18 审查修复）：期间 run() 不单独 commit，
        异常统一回滚，避免中途失败留下半成品。"""
        if getattr(self, "_in_tx", False):
            yield self
            return
        if self.conn.in_transaction:
            self.conn.commit()
        self.conn.execute("BEGIN IMMEDIATE")
        self._in_tx = True
        try:
            yield self
            self.conn.commit()
        except Exception:
            self.conn.rollback()
            raise
        finally:
            self._in_tx = False

    # ------------------------------------------------------------ 集合
