# -*- coding: utf-8 -*-
"""把 DOCX 里的结构图从位图升级为矢量（SVG + PNG fallback）。

22_ELN 的 recexport.build_docx 用 python-docx 的 add_picture(PNG)，生成的是
位图；这里在其产出的 docx 上做一次 OOXML 后处理，把 SVG 作为 ``a:svgBlip``
注入到图片节点，PNG 保留作 fallback：
  * Word 2016+ / WPS 新版：读 svgBlip，显示矢量，无限放大不糊；
  * 老版本 Word：忽略扩展，仍显示 PNG。
PDF 侧 fpdf2 已直接嵌 SVG（recexport.build_pdf），本来就是矢量，无需处理。

只改 docx 的 zip 内容，不动 22_ELN 源码；实测见 _test/probe_vector.py。
"""
from __future__ import annotations

import zipfile
from pathlib import Path

from lxml import etree

_A = "http://schemas.openxmlformats.org/drawingml/2006/main"
_R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_ASVG = "http://schemas.microsoft.com/office/drawing/2016/SVG/main"
_EXT_URI = "{96DAC541-7B7A-43D3-8B79-37D633B846F1}"
_REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"
_CT_NS = "http://schemas.openxmlformats.org/package/2006/content-types"
_NS = {"a": _A, "r": _R}

# SVG 里不能带 HTML 注释（Word 会当非法 XML）；RDKit 反应式 SVG 有 <!-- -->。
import re as _re


def _clean_svg(svg: str) -> str:
    return _re.sub(r"<!--.*?-->", "", svg or "", flags=_re.S).strip()


def inject_svg(path: str | Path, svg_text: str | None) -> bool:
    """给已生成的 docx 注入矢量图。成功返回 True；无图或不适用返回 False。"""
    svg = _clean_svg(svg_text) if svg_text else ""
    if not svg or "<svg" not in svg:
        return False
    path = Path(path)
    with zipfile.ZipFile(path) as z:
        files = {n: z.read(n) for n in z.namelist()}

    docxml = etree.fromstring(files["word/document.xml"])
    blips = docxml.findall(".//a:blip", _NS)
    if not blips:
        return False
    # recexport.build_docx 只有一张结构图；有多个时只给第一个（结构式）加矢量
    blip = blips[0]
    if blip.find(".//{%s}svgBlip" % _ASVG) is not None:
        return False                              # 已经注入过

    rels = etree.fromstring(files["word/_rels/document.xml.rels"])
    svg_name = "word/media/image_vector.svg"
    files[svg_name] = svg.encode("utf-8")

    # 找一个不冲突的 rId
    used = {r.get("Id") for r in rels}
    rid = "rIdVectorSvg"
    i = 1
    while rid in used:
        rid = f"rIdVectorSvg{i}"
        i += 1
    etree.SubElement(rels, "{%s}Relationship" % _REL_NS, Id=rid,
                     Type=_R + "/image", Target="media/image_vector.svg")

    ext_lst = etree.SubElement(blip, "{%s}extLst" % _A)
    ext = etree.SubElement(ext_lst, "{%s}ext" % _A, uri=_EXT_URI)
    svg_blip = etree.SubElement(ext, "{%s}svgBlip" % _ASVG)
    svg_blip.set("{%s}embed" % _R, rid)

    # Content_Types 缺 svg 声明会导致 Word / python-docx 打不开（实测坑）
    ct = etree.fromstring(files["[Content_Types].xml"])
    if not any(e.get("Extension", "").lower() == "svg" for e in ct):
        etree.SubElement(ct, "{%s}Default" % _CT_NS, Extension="svg",
                         ContentType="image/svg+xml")
    files["[Content_Types].xml"] = etree.tostring(
        ct, xml_declaration=True, encoding="UTF-8", standalone=True)
    files["word/document.xml"] = etree.tostring(
        docxml, xml_declaration=True, encoding="UTF-8", standalone=True)
    files["word/_rels/document.xml.rels"] = etree.tostring(
        rels, xml_declaration=True, encoding="UTF-8", standalone=True)

    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in files.items():
            z.writestr(name, data)
    return True
