# -*- coding: utf-8 -*-
"""反应记录导出 PDF / DOCX 的右下角电子签名与实验日期。

右下角两行：
    实验人：[手写签名（两张随机之一）]
    实验日期：YYYY-MM-DD        （创建该反应的初始时间）

- 素材：assets/signature_1.png、signature_2.png（由 tools/make_signatures.py 抠图生成）
- 尺寸/位置常量集中在此，便于后续微调：SIGNATURE_WIDTH_MM / RIGHT_MM / BOTTOM_MM
- 只对反应生效（见 recexport.build_pdf / build_docx），药剂不添加
- 设环境变量 ELN_SIGNATURE=0 可临时关闭签名
"""
from __future__ import annotations

import os
import random
from pathlib import Path

ASSETS = Path(__file__).resolve().parents[3] / "assets"
SIGNATURES = ("signature_1.png", "signature_2.png")
LABEL = "实验人："
DATE_LABEL = "实验日期："

# 宽度 2 cm（高度按原图比例约 0.9 cm）；距右 16 mm、距底 16 mm，与页边距对齐
SIGNATURE_WIDTH_MM = 20.0
RIGHT_MM = 16.0
BOTTOM_MM = 16.0
LABEL_WIDTH_MM = 20.0
DATE_LINE_MM = 6.0


def enabled() -> bool:
    return os.environ.get("ELN_SIGNATURE", "1") != "0"


def paths() -> list[Path]:
    return [ASSETS / name for name in SIGNATURES if (ASSETS / name).is_file()]


def pick() -> Path | None:
    if not enabled():
        return None
    ps = paths()
    return random.choice(ps) if ps else None


def bottom_reserve_mm() -> float:
    """正文底部需要为页脚签名/日期预留的高度（mm）。

    FPDF 的自动换页按 b_margin 截断正文；签名从「距底 BOTTOM_MM + DATE_LINE_MM
    + 签名高度」处开始，因此反应 PDF 必须把 b_margin 至少设成这个值再开始写正文，
    否则长文行的底部会与签名/日期重叠。
    """
    heights: list[float] = []
    for p in paths():
        try:
            from PIL import Image
            with Image.open(p) as im:
                heights.append(SIGNATURE_WIDTH_MM * im.height / im.width)
        except Exception:                  # noqa: BLE001 —— 缺素材时按默认页脚高度预留
            continue
    h_sig = max(heights) if heights else 10.0
    return BOTTOM_MM + DATE_LINE_MM + h_sig + 2.0


def stamp_pdf_page(pdf, fam: str = "helvetica", date_text: str = "") -> None:
    """在 fpdf2 当前页右下角盖「实验人：签名」+「实验日期：YYYY-MM-DD」，不改光标。"""
    p = pick()
    if p is None:
        return
    try:
        from PIL import Image
        with Image.open(p) as im:
            h = SIGNATURE_WIDTH_MM * im.height / im.width
        x_sig = pdf.w - RIGHT_MM - SIGNATURE_WIDTH_MM
        # 签名上方留出日期行，日期位于签名正下方
        y_sig = pdf.h - BOTTOM_MM - DATE_LINE_MM - h
        x_label = x_sig - LABEL_WIDTH_MM
        cx, cy = pdf.get_x(), pdf.get_y()
        auto = pdf.auto_page_break
        old_margin = getattr(pdf, "b_margin", 16)
        pdf.set_auto_page_break(auto=False)   # 盖章本身绝不能触发自动分页
        try:
            pdf.set_font(fam, size=12)
            pdf.set_xy(x_label, y_sig + h - 4.0)
            pdf.cell(LABEL_WIDTH_MM, 6, LABEL, align="RIGHT")
            pdf.image(str(p), x=x_sig, y=y_sig, w=SIGNATURE_WIDTH_MM)
            if date_text:
                pdf.set_xy(x_sig - 24.0, y_sig + h + 1.0)
                pdf.cell(SIGNATURE_WIDTH_MM + 24.0, DATE_LINE_MM,
                         DATE_LABEL + date_text, align="RIGHT")
        finally:
            # 保留调用方为正文预留的底部边距（反应 PDF 必须容纳签名/日期页脚）。
            pdf.set_auto_page_break(auto=auto, margin=old_margin)
            pdf.set_xy(cx, cy)
    except Exception:  # noqa: BLE001
        pass


def stamp_docx(doc, date_text: str = "") -> None:
    """DOCX 页脚右下角「实验人：签名」+「实验日期：YYYY-MM-DD」。

    python-docx 无法预知 Word 最终分页，故开启 evenAndOddHeaders，
    把两张签名随机分配到奇/偶页页脚：每页右下角都取两张之一，
    且每次导出随机决定奇偶对应（非固定顺序）。
    """
    ps = paths()
    if not enabled() or not ps:
        return
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Mm, Pt

    settings = doc.settings.element
    if settings.find(qn("w:evenAndOddHeaders")) is None:
        settings.append(OxmlElement("w:evenAndOddHeaders"))
    sec = doc.sections[0]
    sec.different_first_page_header_footer = False
    chosen = ps[:] if len(ps) == 1 else random.sample(ps, 2)
    for footer, pth in ((sec.footer, chosen[0]),
                        (sec.even_page_footer, chosen[-1])):
        fp = footer.paragraphs[0] if footer.paragraphs else footer.add_paragraph()
        fp.text = ""
        fp.alignment = WD_ALIGN_PARAGRAPH.RIGHT
        r = fp.add_run(LABEL)
        r.font.size = Pt(12)
        fp.add_run().add_picture(str(pth), width=Mm(SIGNATURE_WIDTH_MM))
        if date_text:
            dp = footer.add_paragraph()
            dp.alignment = WD_ALIGN_PARAGRAPH.RIGHT
            dr = dp.add_run(DATE_LABEL + date_text)
            dr.font.size = Pt(10.5)
