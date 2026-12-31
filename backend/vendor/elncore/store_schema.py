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
from datetime import datetime, timezone

from paths import app_dir

HERE = app_dir()
DB_PATH = os.path.join(HERE, "eln.db")            # 默认：第一个账户 / 命令行
ATTACH_DIR = os.path.join(HERE, "attachments")    # 兼容旧调用

# 集合选择器的哨兵：代表「collection_id IS NULL」的未归类条目。
# 数据库里永不允许样品/反应落 NULL（见 default_collection_id / _coerce_coll），
# 这个哨兵只用于「万一出现 NULL」时仍能从界面查到它们，以及自检审计。
ORPHAN = "__orphan__"

# 当前登录账户的数据子目录（"" = 根目录，其余形如 users/u_xxxx）。
# 每个账户一套 eln.db + attachments/，这就是「各用户数据隔离」的落点。
_DATA_DIR = ""


def set_data_dir(rel: str = ""):
    """在打开 Store 之前调用，切到某个账户的数据目录。"""
    global _DATA_DIR
    _DATA_DIR = rel or ""
    os.makedirs(attach_dir_path(), exist_ok=True)


def data_root() -> str:
    return os.path.join(app_dir(), _DATA_DIR) if _DATA_DIR else app_dir()


def db_path() -> str:
    return os.path.join(data_root(), "eln.db")


def attach_dir_path() -> str:
    return os.path.join(data_root(), "attachments")


# ------------------------------------------------------------ 附件磁盘布局
# attachments/<集合链>/<反应 | 样品>/<文件>
#   * 集合可嵌套，逐级镜像；没有集合的记录落 _未归类/
#   * 目录名带 ID（集合 _c12 / 反应 反应_R57_xxx / 样品 样品_S23_xxx）：
#     改名最多让目录名过时，不会让路径失效，同名集合也不会互相覆盖。
#   * 重名文件只在各自目录里去重，不再是全库抢一个文件名。
UNFILED = "_未归类"
_PATH_LIMIT = 235                 # Windows 260 限制，给盘符和临时后缀留余量
_BAD_CHARS = re.compile(r'[\\/:*?"<>|\x00-\x1f]')
_RESERVED = ({"CON", "PRN", "AUX", "NUL"}
             | {f"COM{i}" for i in range(1, 10)}
             | {f"LPT{i}" for i in range(1, 10)})


def safe_seg(text, fallback="未命名", limit=40) -> str:
    """把名字变成可用目录名：非法字符换 _、去首尾点和空格、限长、避开设备名。"""
    s = _BAD_CHARS.sub("_", str(text or ""))
    s = re.sub(r"\s+", " ", s).strip().strip(".")
    s = s[:limit].strip().strip(".")
    if not s:
        s = fallback
    if s.split(".")[0].upper() in _RESERVED:
        s = "_" + s
    return s


SCHEMA = """
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS collections (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    name      TEXT NOT NULL,
    parent_id INTEGER REFERENCES collections(id) ON DELETE CASCADE,
    kind      TEXT NOT NULL DEFAULT 'reaction',   -- 'reaction' 反应库 / 'sample' 药剂库，同级互不隶属
    is_default INTEGER DEFAULT 0,                -- 每类恰有一个默认库，禁止删除整库
    locked    INTEGER DEFAULT 0                  -- 库级锁定：含子库禁止新增/移动/改名/删除
);

CREATE TABLE IF NOT EXISTS samples (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    code          TEXT,
    name          TEXT NOT NULL,
    name_en       TEXT,                       -- 英文名（与中文名 name 并列）
    cas           TEXT,
    smiles        TEXT,
    molfile       TEXT,
    formula       TEXT,
    mw            REAL,
    amount        REAL,
    unit          TEXT DEFAULT 'g',
    purity        TEXT,
    state         TEXT,
    location      TEXT,
    note          TEXT,
    roles         TEXT,
    supplier      TEXT,
    batch         TEXT,
    expiry_date   TEXT,
    storage_cond  TEXT,
    opened_date   TEXT,
    stock_min     TEXT,
    location_path TEXT,                 -- 层级库位：设备/层架/盒/孔
    hazard        TEXT,
    sds_url       TEXT,
    hazard_class  TEXT,
    control_type  TEXT,
    filing_no     TEXT,
    dual_lock     INTEGER,
    tags          TEXT,
    anomer        TEXT,                   -- 端基构型：手动 α/β（空=未填，导出时可按结构推定）
    collection_id INTEGER REFERENCES collections(id) ON DELETE SET NULL,
    created       TEXT,
    updated       TEXT,
    locked        INTEGER DEFAULT 0,
    locked_at     TEXT
);

CREATE TABLE IF NOT EXISTS reactions (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    code          TEXT,
    title         TEXT NOT NULL,
    procedure     TEXT,
    conditions    TEXT,
    yield_pct     REAL,
    note          TEXT,
    tags          TEXT,
    collection_id INTEGER REFERENCES collections(id) ON DELETE SET NULL,
    created       TEXT,
    updated       TEXT,
    locked        INTEGER DEFAULT 0,
    locked_at     TEXT
);

CREATE TABLE IF NOT EXISTS reaction_components (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    reaction_id INTEGER NOT NULL REFERENCES reactions(id) ON DELETE CASCADE,
    sample_id   INTEGER REFERENCES samples(id) ON DELETE SET NULL,
    role        TEXT NOT NULL,
    equivalents REAL,
    amount      REAL,
    unit        TEXT,
    actual      REAL,               -- 实测称量（固定存克），驱动实际产率
    label       TEXT,
    ref_code    TEXT,               -- 手填编号/名称（按反应式回填结构后保留）
    mw          REAL,               -- 手动摩尔质量；关联药剂为空时用它算用量
    source      TEXT                -- 来源：'scheme' = 反应式自动生成；NULL = 手动
);

CREATE TABLE IF NOT EXISTS attachments (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    owner_type TEXT NOT NULL,
    owner_id   INTEGER NOT NULL,
    kind       TEXT,
    title      TEXT,
    path       TEXT,
    note       TEXT
);

CREATE TABLE IF NOT EXISTS drawings (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    owner_type TEXT NOT NULL,
    owner_id   INTEGER NOT NULL,
    title      TEXT,
    kind       TEXT DEFAULT 'structure',   -- structure / scheme
    data       TEXT,                      -- JSON: 原子、键、标签、箭头，可再编辑
    smiles     TEXT,
    ket        TEXT,                      -- Ketcher 原生 KET：保留文字标注（molfile/rxn 会丢）
    svg        TEXT,                      -- Ketcher 导出的 SVG 快照：供列表/报告显示文字
    png        TEXT,                      -- Ketcher PNG 快照(data URL)：DOCX 位图兜底也带文字
    created    TEXT,
    updated    TEXT
);

CREATE TABLE IF NOT EXISTS blocks (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    owner_type TEXT NOT NULL,             -- sample / reaction
    owner_id   INTEGER NOT NULL,
    kind       TEXT NOT NULL DEFAULT 'text',  -- text / step / chem / table / calc
    content    TEXT,                      -- JSON，按 kind 解释
    position   INTEGER DEFAULT 0,         -- 从 0 开始，越大越靠下
    created    TEXT,
    updated    TEXT
);

-- 记录版本快照（保险）：LWW 寄存器实现。
-- 主键 (owner_type, owner_id, kind) 保证同一种记录同一种类型永远只存 1 行——
-- INSERT OR REPLACE 直接覆盖旧快照，无需「累加后删旧」的剪枝，零堆积、无竞态。
-- kind='save' 由「保存」按钮写入，kind='finalize' 由「定稿」写入；二者各只留最新一份。
CREATE TABLE IF NOT EXISTS record_versions (
    owner_type TEXT    NOT NULL,
    owner_id   INTEGER NOT NULL,
    kind       TEXT    NOT NULL,          -- 'save' | 'finalize'
    created    TEXT,
    data       TEXT,                      -- JSON：字段 + 组成/绘制/笔记块
    PRIMARY KEY (owner_type, owner_id, kind)
);

-- 审计追踪（append-only，哈希链防篡改；对齐 ALCOA+ / 21 CFR Part 11）
CREATE TABLE IF NOT EXISTS audit_log (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    ts        TEXT NOT NULL,              -- UTC ISO-8601
    actor     TEXT NOT NULL,              -- 操作者（账户名或 local）
    action    TEXT NOT NULL,              -- create / update / delete / sign / restore ...
    kind      TEXT,                       -- sample / reaction / component / attachment ...
    oid       INTEGER,
    summary   TEXT,                       -- 可读摘要
    before    TEXT,                       -- JSON 摘要（无大字段）
    after     TEXT,                       -- JSON 摘要
    prev_hash TEXT,                       -- 上一条哈希
    hash      TEXT NOT NULL               -- SHA-256 链式摘要
);

-- 库存消耗流水（每次实际投料/手动消耗留痕；deduct_key 保证组分重复编辑不重复扣减）
CREATE TABLE IF NOT EXISTS stock_consumption (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    sample_id     INTEGER NOT NULL,
    reaction_id   INTEGER,
    component_id  INTEGER,
    deduct_key    TEXT,
    amount        REAL,
    unit          TEXT,
    deducted      REAL,
    actor         TEXT,
    note          TEXT,
    created       TEXT
);
CREATE INDEX IF NOT EXISTS idx_cons_sample ON stock_consumption(sample_id);

CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT
);

CREATE INDEX IF NOT EXISTS idx_samples_coll ON samples(collection_id);
CREATE INDEX IF NOT EXISTS idx_reactions_coll ON reactions(collection_id);
CREATE INDEX IF NOT EXISTS idx_att_owner ON attachments(owner_type, owner_id);
CREATE INDEX IF NOT EXISTS idx_draw_owner ON drawings(owner_type, owner_id);
CREATE INDEX IF NOT EXISTS idx_blocks_owner ON blocks(owner_type, owner_id, position);
CREATE INDEX IF NOT EXISTS idx_audit_ts ON audit_log(ts);
CREATE INDEX IF NOT EXISTS idx_audit_obj ON audit_log(kind, oid);
"""

from reaction_roles import SAMPLE_MAIN_CATEGORIES, FUNCTION_TAGS  # noqa: E402

# 兼容旧导出：新的药剂标签词表（主类别 + 功能标签）
ROLES = list(SAMPLE_MAIN_CATEGORIES) + list(FUNCTION_TAGS)


def parse_roles(text) -> list:
    """把逗号分隔的标签拆成列表；兼容中文逗号，不再按 / 拆（新标签含「高纯/专用试剂」等）。"""
    if not text:
        return []
    out: list = []
    for part in str(text).replace("，", ",").split(","):
        p = part.strip()
        if p and p not in out:
            out.append(p)
    return out


def now() -> str:
    """带时区偏移的本地时间（ISO 8601，分钟精度），如 ``2026-12-27T14:56+08:00``。

    2026-12-27 起记录时间戳带偏移，跨设备/跨时区语义明确；历史库里的
    ``YYYY-MM-DD HH:MM`` 无时区字符串由 :func:`parse_ts` 兼容解析。
    """
    return datetime.now().astimezone().isoformat(timespec="minutes")


def parse_ts(value: str | None, default_tz: timezone | None = None) -> datetime | None:
    """把记录时间解析成 aware datetime，兼容新旧两种格式。

    - 新格式：``2026-12-27T14:56+08:00``（ISO 8601 带偏移）
    - 旧格式：``2026-12-27 14:56`` / ``2026-12-27 14:56:03``（无偏移，
      按本机时区解释；``default_tz`` 可覆盖）
    """
    s = str(value or "").strip()
    if not s:
        return None
    try:
        dt = datetime.fromisoformat(s.replace(" ", "T", 1))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=default_tz or datetime.now().astimezone().tzinfo)
    return dt


def fmt_ts(value: str | None, tz=None, fmt: str = "%Y-%m-%d %H:%M") -> str:
    """按目标时区格式化记录时间；无法解析时返回空串。

    ``tz`` 可为 ``zoneinfo.ZoneInfo``、``datetime.timezone`` 或 IANA 时区名；
    为空则用本机时区。
    """
    dt = parse_ts(value)
    if dt is None:
        return ""
    if isinstance(tz, str):
        try:
            from zoneinfo import ZoneInfo
            tz = ZoneInfo(tz)
        except Exception:  # noqa: BLE001  非法时区名退回本机
            tz = None
    return dt.astimezone(tz).strftime(fmt) if tz else dt.astimezone().strftime(fmt)


def _norm_fs_path(p: str) -> str:
    """Windows 路径比较规范：绝对化 + 规范化 + 忽略大小写。"""
    return os.path.normcase(os.path.normpath(os.path.abspath(str(p))))
