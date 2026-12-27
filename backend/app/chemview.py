# -*- coding: utf-8 -*-
"""结构式渲染：直接复用 22_ELN 的 chem.py，避免两套画法走样。

22_ELN 那边已经调好了「骨架式、碳氢不画、杂原子氢保留、标 R/S」这套规则，
这里只做缓存和 HTTP 包装，不再自己写 RDKit 参数。
"""
from __future__ import annotations

import hashlib
import sys
from functools import lru_cache

from .config import src_path

_PLACEHOLDER = (
    '<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}">'
    '<rect width="100%" height="100%" fill="#ffffff"/>'
    '<text x="50%" y="50%" text-anchor="middle" dominant-baseline="middle" '
    'font-family="system-ui, sans-serif" font-size="12" fill="#9aa3af">无结构</text></svg>'
)


def _chem():
    src = str(src_path())
    if src not in sys.path:
        sys.path.insert(0, src)
    import chem  # noqa: PLC0415  —— 延迟导入：没配好 ELN_SRC 时也能起服务
    return chem


@lru_cache(maxsize=512)
def svg_from_molblock(block: str, w: int, h: int) -> str:
    mol = _chem().parse_molblock(block, sanitize=True, removeHs=False)
    if mol is None:
        return _PLACEHOLDER.format(w=w, h=h)
    return _chem().render_svg(mol, w, h) or _PLACEHOLDER.format(w=w, h=h)


@lru_cache(maxsize=512)
def svg_from_smiles(smiles: str, w: int, h: int) -> str:
    svg = _chem().render_smiles_svg(smiles, w, h)
    return svg or _PLACEHOLDER.format(w=w, h=h)


def etag(*parts) -> str:
    raw = "|".join(str(p) for p in parts).encode("utf-8", "ignore")
    return '"' + hashlib.sha1(raw).hexdigest()[:16] + '"'
