# -*- coding: utf-8 -*-
"""日志脱敏：在落盘/显示前遮蔽 URL 查询参数、口令与 Cookie/Authorization。

日志用于排障，但不应把一次性票据、登录凭据等长期留在磁盘上。本模块只做
保守的“已知敏感字段”替换，不改变业务数据；审计导出不走这里（审计需要原文）。
"""
from __future__ import annotations

import logging
import re
from typing import Any

MASK = "***"

# 各模式按“最具体 → 最宽泛”顺序应用；替换后的 *** 不会被后续模式再次改写。
_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    # Authorization: Bearer <token>（先于普通 key=value，避免只遮住 Bearer 一词）
    (re.compile(r"(?i)\b(Bearer\s+)[A-Za-z0-9._~+/=-]+"), r"\1" + MASK),
    # HTTP 头/日志行内的 Cookie、Set-Cookie、Authorization 等：遮蔽到行尾
    (re.compile(
        r"(?im)((?:^|[\s,{(\[])(?:proxy-authorization|authorization|set-cookie|cookie|x-api-key)"
        r"\s*[:=]\s*)([^\r\n]+)"), r"\1" + MASK),
    # URL 查询串/片段中的敏感参数（ticket 是外部浏览器查看附件/打印页的短时票据）
    (re.compile(
        r"(?i)([?&#](?:ticket|token|access_token|refresh_token|password|passwd|pwd|secret|"
        r"api_key|apikey|access_key|signature|auth|cas_key)=)([^&#\s'\"<>]+)"), r"\1" + MASK),
    # 单/双引号包裹的键（JSON 摘要、Python dict repr 等）
    (re.compile(
        r"(?i)([\"'](?:password|passwd|pwd|ticket|token|access_token|refresh_token|secret|"
        r"api_key|apikey|access_key|authorization|proxy-authorization|cookie|set-cookie|"
        r"signature|cas_key)[\"']\s*[:=]\s*)([\"'])(.*?)(\2)"), r"\1\2" + MASK + r"\4"),
    # 裸键 + 引号值：password='x' / ticket="x"（日志/异常文本里常见）
    (re.compile(
        r"(?i)(\b(?:password|passwd|pwd|ticket|token|access_token|refresh_token|secret|"
        r"api_key|apikey|access_key|authorization|proxy-authorization|cookie|set-cookie|"
        r"signature|cas_key)\b\s*[=:]\s*)([\"'])(.*?)(\2)"), r"\1\2" + MASK + r"\4"),
    # 裸 key=value / key: value
    (re.compile(
        r"(?i)(\b(?:password|passwd|pwd|ticket|token|access_token|refresh_token|secret|"
        r"api_key|apikey|access_key|signature|cas_key)\b\s*[=:]\s*)"
        r"(?!\*\*\*)([^&\s,;}\"']+)"), r"\1" + MASK),
)


def redact_sensitive(text: str) -> str:
    """返回脱敏后的文本；None/非字符串原样返回由调用方处理。"""
    if not text:
        return text
    for pattern, repl in _PATTERNS:
        text = pattern.sub(repl, text)
    return text


def _redact_value(value: Any) -> Any:
    if isinstance(value, str):
        return redact_sensitive(value)
    if isinstance(value, bytes):
        try:
            return redact_sensitive(value.decode("utf-8", "replace")).encode("utf-8")
        except Exception:                          # noqa: BLE001
            return value
    if isinstance(value, tuple):
        return tuple(_redact_value(v) for v in value)
    if isinstance(value, dict):
        return {k: _redact_value(v) for k, v in value.items()}
    return value


class RedactingFilter(logging.Filter):
    """在格式化前改写 record 的 msg/args，覆盖第三方 handler（如 uvicorn）。"""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            # 关键：带 %s 占位符的 record.msg 不能在这里直接改写，否则会把
            # 占位符当成敏感值换掉，导致 `TypeError: not all arguments converted`。
            # 有 args 时只脱敏 args（值）；最终整行由 RedactingFormatter 再兜底。
            if isinstance(record.msg, str) and not record.args:
                record.msg = redact_sensitive(record.msg)
            if record.args:
                record.args = _redact_value(record.args)
            if record.exc_text:
                record.exc_text = redact_sensitive(record.exc_text)
        except Exception:                          # noqa: BLE001 — 日志脱敏绝不能拖垮业务
            pass
        return True


class RedactingFormatter(logging.Formatter):
    """对最终格式化结果（含异常堆栈）统一脱敏。"""

    def format(self, record: logging.LogRecord) -> str:
        return redact_sensitive(super().format(record))
