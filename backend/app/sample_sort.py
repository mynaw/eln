# -*- coding: utf-8 -*-
"""药剂统一排序：首数字 → 字母 → 中文拼音首字母，同类内自然序。

排序规则（2026-12-27 起长期约定，所有药剂列表与下拉统一使用）：
  1. 数字开头优先（自然序：2 在 10 前，如 2F-uridine < 10-碘）
  2. 英文/字母开头次之（不区分大小写，A < a < B）
  3. 中文开头按拼音首字母（阿 < 核 < 尿 < 王 < 腺），中文名里的数字段也按自然序
  4. 其它符号末尾

拼音实现按优先级降级，保证没有第三方库也能工作：
  pypinyin → Windows 系统 CompareStringEx(zh-CN, SORT_DIGITSASNUMBERS) → 码点兜底
"""
from __future__ import annotations

import ctypes
import re
from ctypes import wintypes
from functools import total_ordering

try:
    from pypinyin import lazy_pinyin as _lazy_pinyin
except ImportError:  # 未安装 pypinyin 时走系统内置排序
    _lazy_pinyin = None

_NUM = re.compile(r"[0-9]+")


def _natural(text: str) -> tuple:
    """把数字段转成整数，实现 2 < 10 的自然序。"""
    out = []
    pos = 0
    for m in _NUM.finditer(text):
        seg = text[pos:m.start()].lower()
        if seg:
            out.append((1, seg))
        out.append((0, int(m.group())))
        pos = m.end()
    tail = text[pos:].lower()
    if tail:
        out.append((1, tail))
    return tuple(out)


def _category(ch: str) -> int:
    # 与前端 sortutil.ts 的 /[0-9]/、/[A-Za-z]/、CJK 区间判定保持一致。
    if ch.isascii() and ch.isdigit():
        return 0
    if ch.isascii() and ch.isalpha():
        return 1
    if "\u4e00" <= ch <= "\u9fff":
        return 2
    return 3


def _win_compare(a: str, b: str) -> int:
    """Windows zh-CN 系统拼音比较；数字段按数值自然序，失败退回码点比较。"""
    try:
        fn = ctypes.windll.kernel32.CompareStringEx
        fn.argtypes = [wintypes.LPCWSTR, wintypes.DWORD,
                       wintypes.LPCWSTR, wintypes.INT,
                       wintypes.LPCWSTR, wintypes.INT,
                       ctypes.c_void_p, ctypes.c_void_p, wintypes.LPARAM]
        fn.restype = wintypes.INT
        flags = 0x00000001 | 0x00000002 | 0x00000008   # IGNORECASE | IGNOREWIDTH | SORT_DIGITSASNUMBERS
        r = fn("zh-CN", flags, a, -1, b, -1, None, None, 0)
        if r in (1, 2, 3):
            return r - 2
    except Exception:  # noqa: BLE001
        pass
    try:
        fn = ctypes.windll.kernel32.CompareStringW
        fn.argtypes = [wintypes.DWORD, wintypes.DWORD,
                       wintypes.LPCWSTR, wintypes.INT,
                       wintypes.LPCWSTR, wintypes.INT]
        fn.restype = wintypes.INT
        flags = 0x00000001 | 0x00000002   # IGNORECASE | IGNOREWIDTH
        r = fn(0x0804, flags, a, -1, b, -1)
        if r in (1, 2, 3):
            return r - 2
    except Exception:  # noqa: BLE001
        pass
    return (a > b) - (a < b)


@total_ordering
class _WinPinyin:
    """把 Windows 拼音比较包装成可放入排序键元组的对象。"""

    __slots__ = ("text",)

    def __init__(self, text: str):
        self.text = text

    def __eq__(self, other) -> bool:
        return isinstance(other, _WinPinyin) and _win_compare(self.text, other.text) == 0

    def __lt__(self, other) -> bool:
        return isinstance(other, _WinPinyin) and _win_compare(self.text, other.text) < 0


def _pinyin_natural(s: str) -> tuple:
    """拼音 token 拼接后做自然数字段切分，保证「尿嘧啶2 < 尿嘧啶10」。"""
    return _natural(" ".join(_lazy_pinyin(s)).lower())


def _key_pinyin(s: str) -> tuple:
    if not s:
        return (3, (), "")
    cat = _category(s[0])
    if cat == 0:
        return (0, _natural(s), s)
    if cat == 1:
        return (1, _natural(s), s)
    if cat == 2:
        return (2, _pinyin_natural(s), _natural(s), s)
    # 符号类也统一用自然段元组，避免空名 () 与字符串 s 比较时报 TypeError。
    return (3, _natural(s), s)


def _key_native(s: str) -> tuple:
    if not s:
        return (3, (), "")
    cat = _category(s[0])
    if cat == 0:
        return (0, _natural(s), s)
    if cat == 1:
        return (1, _natural(s), s)
    if cat == 2:
        return (2, (_WinPinyin(s),), _natural(s), s)
    return (3, _natural(s), s)


def sample_sort_key(name: str | None) -> tuple:
    """生成药剂名排序键（pypinyin 可用时用拼音自然序，否则用系统拼音）。"""
    s = str(name or "").strip()
    if _lazy_pinyin is not None:
        try:
            return _key_pinyin(s)
        except Exception:  # noqa: BLE001
            pass
    return _key_native(s)


def sort_samples(items: list[dict], field: str = "name") -> list[dict]:
    """稳定排序；整批统一走一条拼音实现，避免 pypinyin 异常时混用两种键类型。"""
    names = [str(r.get(field) or "").strip() for r in items]
    if _lazy_pinyin is not None:
        try:
            keys = [_key_pinyin(s) for s in names]
            order = sorted(range(len(items)), key=lambda i: (keys[i], i))
            return [items[i] for i in order]
        except Exception:  # noqa: BLE001 —— pypinyin 异常时整批降级到系统比较
            pass
    keys = [_key_native(s) for s in names]
    order = sorted(range(len(items)), key=lambda i: (keys[i], i))
    return [items[i] for i in order]
