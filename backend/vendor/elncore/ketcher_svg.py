# -*- coding: utf-8 -*-
"""Repair CJK text in Ketcher/Indigo-generated snapshots.

Ketcher ``generateImage`` uses Indigo's bundled font, which has no CJK glyphs.
Every Chinese character is emitted as the same ``.notdef`` box glyph
(``glyph-0-6`` shares the path of ``glyph-0-0`` in the exported SVG), while
the original text still lives in the drawing's KET JSON.

* :func:`repair_ketcher_svg` replaces broken text lines with vector outlines
  rendered from a system CJK font, so the drawing stays sharp and editable
  artwork elsewhere in the SVG is preserved byte-for-byte.
* :func:`repair_ketcher_png` redraws the same lines on the raster snapshot
  (used as the DOCX fallback image) so even viewers without SVG support show
  the Chinese text.

Only lines containing a ``.notdef`` glyph are touched.  If anything cannot be
matched safely, the original SVG/PNG is returned unchanged.
"""
from __future__ import annotations

import io
import json
import os
import re
from functools import lru_cache
from pathlib import Path
from typing import Any

_GLYPH_RE = re.compile(
    r'<g id="(glyph-[^"]+)">\s*<path[^>]*\bd="([^"]*)"[^>]*/>', re.S)
_GROUP_RE = re.compile(r'<g\b([^>]*)>(.*?)</g>', re.S)
_USE_ONLY_RE = re.compile(r'(?:\s*<use\b[^>]*/>)+\s*', re.S)
_USE_RE = re.compile(r'<use\b[^>]*/>', re.S)
_HREF_RE = re.compile(r'xlink:href="#([^"]+)"')
_X_RE = re.compile(r'(?<![\w-])x="([^"]+)"')
_Y_RE = re.compile(r'(?<![\w-])y="([^"]+)"')
_SVG_SIZE_RE = re.compile(r'<svg\b[^>]*\bwidth="([\d.]+)"[^>]*\bheight="([\d.]+)"', re.S)


def _ket_text_lines(ket: str) -> list[str]:
    """KET text nodes -> lines in document order (one paragraph per line)."""
    try:
        data = json.loads(ket or "")
    except (ValueError, TypeError):
        return []
    out: list[str] = []

    def walk(node: Any) -> None:
        if isinstance(node, dict):
            if node.get("type") == "text" and isinstance(node.get("paragraphs"), list):
                for para in node["paragraphs"]:
                    if not isinstance(para, dict):
                        continue
                    parts = para.get("parts") or []
                    text = "".join(
                        str(p.get("text", "")) for p in parts if isinstance(p, dict))
                    for line in text.splitlines() or [text]:
                        line = line.rstrip("\r")
                        if line:
                            out.append(line)
                return
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    walk(data)
    return out


def _path_xmax(d: str) -> float:
    """Approximate max x in an Indigo glyph path (all commands are absolute)."""
    nums = [float(x) for x in re.findall(r"-?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?", d or "")]
    return max(nums[0::2], default=0.0)


# 默认常用中英文字体（覆盖中文、全角标点、希腊字母、数学/箭头符号）；
# 设置 ELN_SCAN_ALL_FONTS=1 可额外扫描系统 Fonts 目录全部字体。
_CURATED_FONTS = (
    # 中文
    r"C://Windows//Fonts//msyh.ttc",      # 微软雅黑
    r"C://Windows//Fonts//msyhbd.ttc",    # 微软雅黑粗体
    r"C://Windows//Fonts//simsun.ttc",    # 宋体
    r"C://Windows//Fonts//deng.ttf",      # 等线
    r"C://Windows//Fonts//dengb.ttf",     # 等线粗体
    # 英文 / 符号
    r"C://Windows//Fonts//segoeui.ttf",   # Segoe UI
    r"C://Windows//Fonts//seguisym.ttf",  # Segoe UI Symbol（数学/箭头/希腊）
    r"C://Windows//Fonts//arial.ttf",     # Arial
    r"C://Windows//Fonts//arialbd.ttf",   # Arial Bold
    r"C://Windows//Fonts//cambria.ttc",   # Cambria
    r"C://Windows//Fonts//times.ttf",     # Times New Roman
    r"C://Windows//Fonts//symbol.ttf",    # Symbol
)
_FONT_EXTS = (".ttf", ".ttc", ".otf")


@lru_cache(maxsize=1)
def _system_font_paths() -> tuple[str, ...]:
    """本机可用字体：默认常用中英文各几套，可用环境变量扩展至全部系统字体。"""
    seen: set[str] = set()
    out: list[str] = []

    def add(path: str) -> None:
        if path and os.path.isfile(path) and path.lower() not in seen:
            seen.add(path.lower())
            out.append(path)

    env_font = os.environ.get("ELN_CJK_FONT", "").strip()
    if env_font:
        add(env_font)
    for path in _CURATED_FONTS:
        add(path)
    roots = [r.strip() for r in os.environ.get("ELN_FONT_DIRS", "").split(";") if r.strip()]
    if os.environ.get("ELN_SCAN_ALL_FONTS") == "1":
        roots.append(os.path.join(os.environ.get("WINDIR", r"C://Windows"), "Fonts"))
    for root in roots:
        if os.path.isdir(root):
            for f in sorted(Path(root).iterdir()):
                if f.is_file() and f.suffix.lower() in _FONT_EXTS:
                    add(str(f))
    return tuple(out)


def _font_candidates():
    yield from _system_font_paths()


@lru_cache(maxsize=256)
def _font_cmap(path: str, font_number: int = 0):
    """惰性加载单个字体的 cmap；失败返回空字典，不阻塞其它字体。"""
    try:
        from fontTools.ttLib import TTFont
        font = _load_font(path, font_number)
        return font, (font.getBestCmap() or {})
    except Exception:                           # noqa: BLE001
        return None, {}


@lru_cache(maxsize=8)
def _load_font(path: str, font_number: int = 0):
    from fontTools.ttLib import TTFont
    return TTFont(path, fontNumber=font_number)


def _pick_font(text: str):
    """First installed font whose cmap covers every character in text.

    Returns (path, font_number, fontTools font) or None.
    """
    for path in _system_font_paths():
        font, cmap = _font_cmap(path, 0)
        if font is not None and all(ord(ch) in cmap for ch in text if not ch.isspace()):
            return path, 0, font
    return None


@lru_cache(maxsize=4096)
def _resolve_char_font(ch: str):
    """按字符查找本机第一个含该字形的字体，实现跨字体回退。

    Returns (path, font_number, fontTools font, glyph_name) 或 None。
    """
    code = ord(ch)
    for path in _system_font_paths():
        font, cmap = _font_cmap(path, 0)
        if font is not None and code in cmap:
            return path, 0, font, cmap[code]
    return None


def _scan_broken_lines(svg: str, ket: str):
    """Locate SVG use-groups whose text contains `.notdef` glyphs.

    Indigo 常把同一行拆成多个 <g>（并且丢弃空格），因此先按基线 y 与横向邻近
    合并成逻辑行，再与 KET 文本行匹配；只替换含 .notdef 的那一组，保留同行的
    ASCII 组不动。

    Returns ``(svg_width, svg_height, glyph_xmax, repairs)``.
    """
    if not svg or "</defs>" not in svg or not ket:
        return None
    try:
        defs = {gid: d for gid, d in _GLYPH_RE.findall(svg)}
        notdef = defs.get("glyph-0-0")
        if notdef is None:
            return None
        missing_ids = {gid for gid, d in defs.items() if d == notdef}
        glyph_xmax = {gid: _path_xmax(d) for gid, d in defs.items()}
        lines = _ket_text_lines(ket)
        if not lines:
            return None
        split_at = svg.rfind("</defs>") + len("</defs>")
        body = svg[split_at:]

        groups = []
        for match in _GROUP_RE.finditer(body):
            attrs, inner = match.group(1), match.group(2)
            if not _USE_ONLY_RE.fullmatch(inner):
                continue
            uses: list[tuple[str, float, float]] = []
            for tag in _USE_RE.findall(inner):
                href = _HREF_RE.search(tag)
                if not href:
                    uses = []
                    break
                xm, ym = _X_RE.search(tag), _Y_RE.search(tag)
                try:
                    x = float(xm.group(1)) if xm else 0.0
                    y = float(ym.group(1)) if ym else 0.0
                except ValueError:
                    uses = []
                    break
                uses.append((href.group(1), x, y))
            if not uses:
                continue
            groups.append({
                "start": split_at + match.start(),
                "end": split_at + match.end(),
                "attrs": attrs,
                "uses": uses,
                "y": uses[0][2],
                "x0": min(u[1] for u in uses),
                "x1": max(u[1] for u in uses) + (glyph_xmax.get(uses[-1][0]) or 0.0),
                "broken": any(gid in missing_ids for gid, _, _ in uses),
            })
        if not any(g["broken"] for g in groups):
            return None

        # 按基线合并成逻辑行（同一行常被 Indigo 拆成多组）
        merged: list[dict] = []
        for g in sorted(groups, key=lambda x: (round(x["y"]), x["x0"])):
            target = None
            for ml in merged:
                if abs(ml["y"] - g["y"]) <= 1.5 and g["x0"] - ml["x1"] <= 60:
                    target = ml
                    break
            if target is None:
                target = {"y": g["y"], "x1": g["x1"], "groups": []}
                merged.append(target)
            target["groups"].append(g)
            target["x1"] = max(target["x1"], g["x1"])

        used_lines: set[int] = set()
        repairs = []
        for ml in merged:
            if not any(g["broken"] for g in ml["groups"]):
                continue
            ml["groups"].sort(key=lambda x: x["x0"])
            all_uses = [u for g in ml["groups"] for u in g["uses"]]
            li = None
            render_line = None
            for i, line in enumerate(lines):
                if i in used_lines:
                    continue
                if len(line) == len(all_uses):
                    li, render_line = i, line
                    break
                compact = re.sub(r"\s+", "", line)
                if len(compact) == len(all_uses):
                    li, render_line = i, compact
                    break
            if li is None:
                continue
            layout = _layout_chars(render_line, all_uses, glyph_xmax)
            if layout is None:
                continue
            size = layout[2]
            used_lines.add(li)
            offset = 0
            for g in ml["groups"]:
                k = len(g["uses"])
                if g["broken"]:
                    repairs.append({
                        "start": g["start"], "end": g["end"], "attrs": g["attrs"],
                        "line": render_line[offset:offset + k],
                        "uses": g["uses"], "size": size,
                    })
                offset += k
        if not repairs:
            return None
        m = _SVG_SIZE_RE.search(svg)
        width = float(m.group(1)) if m else 952.0
        height = float(m.group(2)) if m else 303.0
        return width, height, glyph_xmax, repairs
    except Exception:                           # noqa: BLE001
        return None


def _layout_chars(line: str, uses: list[tuple[str, float, float]],
                  glyph_xmax: dict[str, float], size_hint: float | None = None):
    """用本机字体（跨字体回退）为整行字符排版。

    Returns (first_x, baseline, size, scale, resolved, advances) 或 None；
    resolved 每项为 (ch, fontTools font, glyph_name, advance_in_base_units)。
    """
    first_x = min(u[1] for u in uses)
    baseline = uses[0][2]
    picked = _pick_font(line)
    base_font = picked[2] if picked else (_font_cmap(_system_font_paths()[0], 0)[0] if _system_font_paths() else None)
    if base_font is None:
        return None
    upem_base = int(base_font["head"].unitsPerEm or 2048)
    resolved = []
    for ch in line:
        if ch.isspace():
            resolved.append((ch, None, None, 0.0))
            continue
        got = _resolve_char_font(ch)
        if got is None:
            return None
        _path, _num, font, gname = got
        fupem = int(font["head"].unitsPerEm or 2048)
        adv = font["hmtx"].metrics[gname][0] * (upem_base / fupem)
        resolved.append((ch, font, gname, adv))
    total_adv = sum(item[3] for item in resolved)
    if total_adv <= 0:
        return None
    if size_hint is None:
        last_x, last_gid = uses[-1][1], uses[-1][0]
        target = (last_x - first_x) + (glyph_xmax.get(last_gid) or 0.0)
        if target <= 0:
            return None
        size = target / (total_adv / upem_base)
    else:
        size = size_hint
    scale = size / upem_base
    return first_x, baseline, size, scale, resolved, [item[3] * scale for item in resolved]


def _render_line_as_paths(line: str, uses: list[tuple[str, float, float]],
                          glyph_xmax: dict[str, float], size_hint: float | None = None) -> str:
    """Render one broken text line with installed system fonts (per-char fallback)."""
    from fontTools.pens.svgPathPen import SVGPathPen

    layout = _layout_chars(line, uses, glyph_xmax, size_hint)
    if layout is None:
        return ""
    first_x, baseline, _size, scale, resolved, advances = layout
    orig_w = ((uses[-1][1] + (glyph_xmax.get(uses[-1][0]) or 0.0))
              - min(u[1] for u in uses))
    adv_w = sum(advances)
    x_factor = max(0.6, min(1.5, orig_w / adv_w)) if adv_w > 0 else 1.0
    sx = scale * x_factor
    parts: list[str] = []
    x = first_x
    for (ch, font, gname, _adv), adv in zip(resolved, advances):
        if font is not None and gname:
            glyph_set = font.getGlyphSet()
            pen = SVGPathPen(glyph_set)
            glyph_set[gname].draw(pen)
            d = pen.getCommands()
            if d:
                parts.append(
                    f'<path d="{d}" transform="translate({x:.4f},{baseline:.4f}) '
                    f'scale({sx:.8f},{-scale:.8f})"/>')
        x += adv * x_factor
    return "\n".join(parts)


def repair_ketcher_svg(svg: str, ket: str) -> str:
    """Return SVG with missing-glyph text lines replaced by system-font outlines."""
    scanned = _scan_broken_lines(svg, ket)
    if scanned is None:
        return svg
    _w, _h, glyph_xmax, repairs = scanned
    out: list[str] = []
    last = 0
    for item in repairs:
        new_inner = _render_line_as_paths(item["line"], item["uses"], glyph_xmax,
                                                     item.get("size"))
        if not new_inner:
            continue
        out.append(svg[last:item["start"]])
        out.append(f"<g{item['attrs']}>\n{new_inner}\n</g>")
        last = item["end"]
    if last == 0:
        return svg
    out.append(svg[last:])
    return "".join(out)


def _rgb_from_group(attrs: str) -> tuple[int, int, int]:
    m = re.search(r'fill="rgb\(([^)]+)\)"', attrs or "")
    if m:
        try:
            vals = [v.strip() for v in m.group(1).split(",")]
            rgb = []
            for v in vals[:3]:
                if v.endswith("%"):
                    rgb.append(max(0, min(255, int(round(float(v[:-1]) * 2.55)))))
                else:
                    rgb.append(max(0, min(255, int(round(float(v))))))
            if len(rgb) == 3:
                return rgb[0], rgb[1], rgb[2]
        except ValueError:
            pass
    return (0, 0, 0)


def repair_ketcher_png(png: bytes, ket: str, svg: str) -> bytes:
    """Redraw broken text lines on the raster snapshot (DOCX fallback image)."""
    if not png or not svg or not ket:
        return png
    scanned = _scan_broken_lines(svg, ket)
    if scanned is None:
        return png
    svg_w, svg_h, glyph_xmax, repairs = scanned
    try:
        from PIL import Image, ImageDraw, ImageFont

        im = Image.open(io.BytesIO(png)).convert("RGBA")
        sx_px, sy_px = im.width / svg_w, im.height / svg_h
        draw = ImageDraw.Draw(im)
        font_cache: dict[tuple[str, int], Any] = {}
        ss = 4                                  # 4 倍超采样，保证小字清晰
        for item in repairs:
            line = item["line"]
            uses = item["uses"]
            layout = _layout_chars(line, uses, glyph_xmax, item.get("size"))
            if layout is None:
                continue
            first_x, baseline, size, _scale, resolved, advances = layout
            last_x = uses[-1][1]
            last_w = glyph_xmax.get(uses[-1][0]) or 0.0
            orig_w = (last_x + last_w) - min(u[1] for u in uses)
            adv_w = sum(advances)
            x_factor = max(0.6, min(1.5, orig_w / adv_w)) if adv_w > 0 else 1.0
            px_size = max(6, int(round(size * sy_px)))
            x0 = first_x * sx_px
            base_y = baseline * sy_px
            x1 = (last_x + last_w) * sx_px
            # 只清除本行基线以上的字高范围，避免抹掉紧邻上一行文字
            top = base_y - size * sy_px * 0.90
            bottom = base_y + size * sy_px * 0.22
            draw.rectangle([x0 - 2, top, x1 + 2, bottom],
                           fill=(255, 255, 255, 255))
            rx0, ry0 = int(x0 - 3), int(top - 1)
            rw = max(1, int(x1 + 4) - rx0)
            rh = max(1, int(bottom + 2) - ry0)
            layer = Image.new("RGBA", (rw * ss, rh * ss), (0, 0, 0, 0))
            ld = ImageDraw.Draw(layer)
            color = _rgb_from_group(item["attrs"]) + (255,)
            x = x0
            for (ch, _font, _gname, _adv), adv in zip(resolved, advances):
                got = _resolve_char_font(ch) if not ch.isspace() else None
                if got is not None:
                    fpath, fnum, _ft, _gn = got
                    key = (fpath, px_size * ss, fnum)
                    if key not in font_cache:
                        try:
                            font_cache[key] = ImageFont.truetype(fpath, px_size * ss, index=fnum)
                        except Exception:       # noqa: BLE001
                            font_cache[key] = None
                    big_font = font_cache[key]
                    if big_font is not None:
                        ld.text(((x - rx0) * ss, (base_y - ry0) * ss), ch,
                                font=big_font, fill=color, anchor="ls")
                x += adv * x_factor * sx_px
            layer = layer.resize((rw, rh), Image.LANCZOS)
            im.alpha_composite(layer, (rx0, ry0))
        buf = io.BytesIO()
        im.save(buf, "PNG")
        return buf.getvalue()
    except Exception:                           # noqa: BLE001 —— 修不了保留原位图
        return png
