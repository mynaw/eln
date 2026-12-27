# -*- coding: utf-8 -*-
"""附件路径解析。

数据库中的附件路径统一存「相对 attachments 根目录」的路径（如
``核苷全合成及修饰_c1/反应_R19_xxx/a.pdf``）；旧库里的绝对路径在
``Store._migrate`` 中会按 ``attachments`` 目录尾段改写为相对路径。

兼容读取：绝对路径如果直接可用（未迁移的旧数据），或者能从路径里的
``attachments`` 段映射到当前数据目录，都能正常打开。这样数据目录迁移、
从备份恢复到新位置后附件仍然可读。
"""
from __future__ import annotations

import os
from pathlib import Path


def _is_within(base: str, candidate: str) -> bool:
    """真实路径是否仍在 base 内（解析符号链接/联接点，忽略 Windows 大小写）。"""
    try:
        b = os.path.normcase(os.path.realpath(base))
        c = os.path.normcase(os.path.realpath(candidate))
        return os.path.commonpath([b, c]) == b
    except (OSError, ValueError):
        return False


def attachment_tail(raw: str) -> str | None:
    """绝对路径里最后一个 ``attachments`` 之后的相对尾段（POSIX 分隔）。"""
    parts = str(raw or "").replace("\\", "/").split("/")
    low = [p.lower() for p in parts]
    idxs = [i for i, p in enumerate(low) if p == "attachments"]
    if idxs and idxs[-1] + 1 < len(parts):
        tail = [p for p in parts[idxs[-1] + 1:] if p]
        if tail:
            return "/".join(tail)
    return None


def normalize_attachment_path(raw: str, attach_dir: str | os.PathLike) -> str:
    """把附件路径归一为相对 attach_dir 的 POSIX 路径；无法判断时原样返回。"""
    raw = str(raw or "").strip()
    if not raw:
        return raw
    if not os.path.isabs(raw):
        return os.path.normpath(raw).replace("\\", "/")
    base = os.path.abspath(os.fspath(attach_dir))
    try:
        rel = os.path.relpath(os.path.abspath(raw), base)
    except ValueError:
        rel = ".."
    if rel and not rel.startswith(".."):
        return rel.replace("\\", "/")
    tail = attachment_tail(raw)
    if tail:
        return tail
    # 同目录下只有文件名可用时也接受
    cand = os.path.join(base, os.path.basename(raw))
    if os.path.isfile(cand):
        return os.path.basename(raw)
    return raw


def resolve_attachment_path(raw: str, attach_dir: str | os.PathLike) -> Path:
    """DB 中的路径 → 当前数据目录下真实可读的 Path（必须位于 attach_dir 内）。

    兼容旧绝对路径：若原绝对路径已在 attach_dir 内则直接返回；否则仅映射到
    最后一个 ``attachments`` 段之后的尾段，或本根下的同名文件。含 ``..`` 或
    指向外部绝对路径的输入返回根内不存在的安全占位，绝不返回根外路径。
    """
    raw = str(raw or "").strip()
    if not raw:
        return Path("")
    base = os.path.abspath(os.fspath(attach_dir))
    invalid = Path(base) / "__invalid_attachment_path__"
    if not os.path.isabs(raw):
        cand = os.path.normpath(os.path.join(base, raw.replace("/", os.sep)))
        return Path(cand) if _is_within(base, cand) else invalid
    try:
        rel = os.path.relpath(os.path.abspath(raw), base)
    except ValueError:
        rel = ".."
    # 先纯字符串判断；只有看似在根内时才 realpath，避免对外部 UNC 路径 I/O。
    if rel and not rel.startswith("..") and _is_within(base, raw):
        return Path(os.path.abspath(raw))
    tail = attachment_tail(raw)
    missing: Path | None = None
    if tail:
        q = Path(os.path.normpath(os.path.join(base, *tail.split("/"))))
        if _is_within(base, str(q)):
            if q.is_file():
                return q
            missing = q
    # 旧数据只剩文件名：仅在本附件根下找同名文件。
    cand = Path(os.path.join(base, os.path.basename(raw.replace("\\", "/"))))
    if _is_within(base, str(cand)) and cand.is_file():
        return cand
    return missing or invalid
