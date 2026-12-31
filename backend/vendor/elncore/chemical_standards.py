# -*- coding: utf-8 -*-
"""药剂安全与分类标准词表（GB 30000 中国 GHS / 危化品目录 / GB/T 37885-2019）。

与前端 frontend/src/standards.ts 保持同步。
"""
from __future__ import annotations

import re

GHS_SIGNALS = ("危险", "警告")

# GB 30000 系列《化学品分类和标签规范》/ UN GHS 危险说明（H 语句）常用代码
GHS_H_CODES: dict[str, str] = {
    "H200": "不稳定爆炸物",
    "H201": "爆炸物；整体爆炸危险",
    "H224": "极易燃液体和蒸气",
    "H225": "高度易燃液体和蒸气",
    "H226": "易燃液体和蒸气",
    "H227": "可燃液体",
    "H228": "易燃固体",
    "H240": "加热可能爆炸",
    "H241": "加热可能造成起火或爆炸危险",
    "H242": "加热可能起火",
    "H250": "暴露在空气中会自燃",
    "H251": "自热；可能起火",
    "H260": "遇水放出可自燃的易燃气体",
    "H261": "遇水放出易燃气体",
    "H270": "可能引起或加剧燃烧；氧化剂",
    "H271": "可能引起燃烧或爆炸；强氧化剂",
    "H272": "可能加剧燃烧；氧化剂",
    "H290": "可能腐蚀金属",
    "H300": "吞咽致命",
    "H301": "吞咽有毒",
    "H302": "吞咽有害",
    "H310": "皮肤接触致命",
    "H311": "皮肤接触有毒",
    "H312": "皮肤接触有害",
    "H314": "造成严重皮肤灼伤和眼损伤",
    "H315": "造成皮肤刺激",
    "H317": "可能造成皮肤过敏反应",
    "H318": "造成严重眼损伤",
    "H319": "造成严重眼刺激",
    "H330": "吸入致命",
    "H331": "吸入有毒",
    "H332": "吸入有害",
    "H334": "吸入可能导致过敏或哮喘病症状或呼吸困难",
    "H335": "可能造成呼吸道刺激",
    "H336": "可能造成昏昏欲睡或眩晕",
    "H340": "可能造成遗传性缺陷",
    "H341": "怀疑会造成遗传性缺陷",
    "H350": "可能致癌",
    "H351": "怀疑会致癌",
    "H360": "可能对生育能力或胎儿造成伤害",
    "H361": "怀疑对生育能力或胎儿造成伤害",
    "H370": "会损害器官",
    "H371": "可能损害器官",
    "H372": "长期或反复接触会对器官造成损害",
    "H373": "长期或反复接触可能损害器官",
    "H400": "对水生生物毒性极大",
    "H410": "对水生生物毒性极大并具有长期持续影响",
    "H411": "对水生生物有毒并具有长期持续影响",
    "H412": "对水生生物有害并具有长期持续影响",
    "H413": "可能对水生生物造成长期持续有害影响",
    "H420": "破坏公众健康和环境，危害臭氧层",
}

# 常用 H 语句（界面快捷勾选）
COMMON_GHS_CODES = (
    "H225", "H226", "H228", "H290", "H301", "H302", "H311", "H312",
    "H314", "H315", "H318", "H319", "H331", "H332", "H335", "H336",
    "H350", "H361", "H372", "H373", "H400", "H410", "H411", "H420",
)

# 管制类别（《危险化学品安全管理条例》23–25 条 + 易制毒/易制爆条例）
CONTROL_TYPES = (
    "易制毒一类", "易制毒二类", "易制毒三类", "易制爆", "剧毒", "普通危化品",
)

# GB/T 37885-2019 十个大类及其一位拉丁字母代码（五位码 = 大类 + 中类2位 + 小类2位）
GB37885_CATEGORIES: tuple[tuple[str, str], ...] = (
    ("基础无机化学试剂", "A"),
    ("基础有机化学试剂", "B"),
    ("高纯化学试剂", "C"),
    ("标准物质/标准样品和对照品", "D"),
    ("化学分析用化学试剂", "E"),
    ("仪器分析用化学试剂", "F"),
    ("生命科学用化学试剂", "G"),
    ("同位素化学试剂", "H"),
    ("专用化学试剂", "I"),
    ("其他化学试剂", "Q"),
)
CATEGORY_PREFIX = dict(GB37885_CATEGORIES)

# 旧 9 类名称（2026-12-29 改版时采用）到国标大类字母的映射；兼容既有记录
LEGACY_CATEGORY_PREFIX: dict[str, tuple[str, ...]] = {
    "基础无机试剂": ("A",),
    "基础有机试剂": ("B",),
    "高纯/专用试剂": ("C", "I"),
    "标准物质/对照品": ("D",),
    "化学分析用试剂": ("E",),
    "仪器分析用试剂": ("F",),
    "生命科学用试剂": ("G",),
    "同位素试剂": ("H",),
    "其他试剂": ("Q",),
}

_H_CODE_RE = re.compile(r"^H\d{3}$")
_CATEGORY_CODE_RE = re.compile(r"^[A-IQ]\d{4}$")
_HAZARD_LIST_NO_RE = re.compile(r"^\d{1,4}$")


def normalize_ghs_codes(text: str | None) -> str:
    """逗号分隔的 H 语句代码规范化：去空白、大写、去重、校验 H+3位数字。"""
    if text is None:
        return ""
    out: list[str] = []
    for part in re.split(r"[,，\s]+", str(text)):
        code = part.strip().upper()
        if not code:
            continue
        if not _H_CODE_RE.match(code):
            raise ValueError(f"H 语句代码格式不正确：{code}（应为 H 加 3 位数字，如 H225）")
        if code not in out:
            out.append(code)
    return ",".join(out)


def normalize_category_code(text: str | None, main: str | None = None) -> str:
    """GB/T 37885-2019 五位编码校验；给定主类别时大类字母须匹配。"""
    code = (text or "").strip().upper()
    if not code:
        return ""
    if not _CATEGORY_CODE_RE.match(code):
        raise ValueError("GB/T 37885 分类编码须为 5 位：1 位大类字母 + 4 位数字（如 B0302）")
    if main:
        allowed = LEGACY_CATEGORY_PREFIX.get(main) or (
            (CATEGORY_PREFIX[main],) if main in CATEGORY_PREFIX else None
        )
        if allowed is not None and code[0] not in allowed:
            raise ValueError(f"主类别「{main}」对应大类代码 {'/'.join(allowed)}，与 {code[0]} 不符")
    return code


def normalize_hazard_list_no(text: str | None) -> str:
    """《危险化学品目录（2015 版）》序号：1–4 位数字。"""
    no = (text or "").strip()
    if not no:
        return ""
    if not _HAZARD_LIST_NO_RE.match(no):
        raise ValueError("危化品目录序号应为 1–4 位数字")
    return no


def format_ghs_codes(text: str | None) -> str:
    """H 语句代码 → 「H225 高度易燃液体和蒸气；…」，未知代码原样保留。"""
    out = []
    for code in (text or "").split(","):
        c = code.strip()
        if not c:
            continue
        out.append(f"{c} {GHS_H_CODES[c]}" if c in GHS_H_CODES else c)
    return "；".join(out)


# ICH Q3C 残留溶剂分级（Class 1 应避免 / Class 2 应限制 / Class 3 低毒）
ICH_SOLVENT_CLASSES = (
    "Class 1", "Class 2", "Class 3", "不适用",
)
ICH_SOLVENT_HINTS = {
    "Class 1": "应避免使用（已知致癌/高毒，如苯、四氯化碳、1,2-二氯乙烷）",
    "Class 2": "应限制使用（如甲醇、乙腈、THF、DMF、甲苯、二氯甲烷）",
    "Class 3": "低毒、可按 GMP 使用（如乙醇、乙酸乙酯、丙酮、异丙醇、水）",
    "不适用": "非溶剂或非 ICH Q3C 管辖物质",
}

# ICH Q3A / Q3C / M7 杂质分类（反应组分）
ICH_IMPURITY_CLASSES = (
    "有机杂质(Q3A)", "无机杂质(Q3A)", "残留溶剂(Q3C)", "致突变杂质(M7)",
)

# RXNO / NameRxn（Carey, Laffan, Thomson & Williams 2006；Org. Biomol. Chem. 4, 2337）
# 12 个顶层反应大类，括号中为已知 RXNO 本体标识
RXNO_CLASSES: tuple[tuple[str, str], ...] = (
    ("杂原子烷基化与芳基化", ""),
    ("酰化及相关过程", ""),
    ("碳-碳键形成", "RXNO:0000002"),
    ("杂环形成反应", "RXNO:0000349"),
    ("保护反应", "RXNO:0000078"),
    ("脱保护反应", "RXNO:0000203"),
    ("还原反应", ""),
    ("氧化反应", ""),
    ("官能团转换(FGI)", "RXNO:0000011"),
    ("官能团加成(FGA)", ""),
    ("拆分反应", ""),
    ("其它反应", ""),
)


def _check_vocab(value, vocab, label: str) -> str:
    v = (value or "").strip()
    if v and v not in vocab:
        raise ValueError(f"{label}不在标准词表中：{v}")
    return v


def normalize_ich_solvent_class(text: str | None) -> str:
    return _check_vocab(text, ICH_SOLVENT_CLASSES, "ICH Q3C 残留溶剂类别")


def normalize_ich_impurity_class(text: str | None) -> str:
    return _check_vocab(text, ICH_IMPURITY_CLASSES, "ICH 杂质类别")


def normalize_rxno_class(text: str | None) -> str:
    return _check_vocab(text, [x[0] for x in RXNO_CLASSES], "RXNO 反应大类")
