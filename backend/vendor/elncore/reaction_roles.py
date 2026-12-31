# -*- coding: utf-8 -*-
"""药剂分类与反应组分角色词表。

参考：
- GB/T 37885-2019《化学试剂 分类》（药剂主类别，按产品用途）
- Open Reaction Database (ORD) ReactionRoleType（单值主角色、后处理/内标/副产物）
- ICH Q11（起始物料 vs 试剂/溶剂/催化剂）、CASREACT（原子贡献判据）
- ChEMU / CLEF 2020 专利反应标注（功能与后处理化合物）
"""
from __future__ import annotations

# 药剂主类别（单选，与 GB/T 37885-2019 十个大类一一对应，代码 A/B/C/D/E/F/G/H/I/Q）
SAMPLE_MAIN_CATEGORIES = (
    "基础无机化学试剂",
    "基础有机化学试剂",
    "高纯化学试剂",
    "标准物质/标准样品和对照品",
    "化学分析用化学试剂",
    "仪器分析用化学试剂",
    "生命科学用化学试剂",
    "同位素化学试剂",
    "专用化学试剂",
    "其他化学试剂",
)

# 2026-12-29 改版时的 9 类旧名；仅用于解析旧库记录，不再作为新选项
LEGACY_SAMPLE_MAIN_CATEGORIES = (
    "基础无机试剂", "基础有机试剂", "高纯/专用试剂", "标准物质/对照品",
    "化学分析用试剂", "仪器分析用试剂", "生命科学用试剂", "同位素试剂", "其他试剂",
)

# 功能标签（可多选，药剂与反应组分共用；与药剂主类别词表互斥，便于同列存储）
FUNCTION_TAGS = (
    "起始物料/构建单元", "酸", "碱", "氧化剂", "还原剂", "催化剂", "配体",
    "溶剂", "共溶剂", "缩合剂", "活化剂", "卤化剂", "氟化剂", "保护基试剂",
    "脱水剂", "干燥剂", "淬灭剂", "螯合剂", "引发剂", "内标", "通用试剂", "其他用途",
)

# 反应组分主角色（单选；单值，与 ORD / ICH Q11 / CASREACT 对齐）
INPUT_ROLES = (
    "起始物料", "反应物", "试剂", "催化剂", "溶剂", "后处理", "内标", "对照标准品", "其他",
)
OUTPUT_ROLES = ("产物", "中间体", "副产物", "副作用产物")
COMPONENT_ROLES = INPUT_ROLES + OUTPUT_ROLES
YIELD_ROLE = "收率"                 # 系统计算行，不作为普通组分角色选项
ALL_ROLES = COMPONENT_ROLES + (YIELD_ROLE,)

# 组分内容列全集：版本恢复、另存分支等“整行复制”路径统一引用这一份清单。
# 以后新增组分级内容字段只改这里，避免某条复制路径漏字段而静默丢数据。
COMPONENT_COPY_FIELDS = (
    "sample_id", "role", "functions", "equivalents", "amount", "unit",
    "actual", "label", "ref_code", "mw", "source", "is_desired_product", "impurity_class",
)

# 界面悬浮定义
ROLE_HINTS = {
    "起始物料": "贡献目标分子核心结构片段的投料（ICH Q11；兼作溶剂时只标此角色，ChEMU 优先级规则）",
    "反应物": "向产物贡献原子、被消耗的投料（ORD REACTANT / CASREACT RCT）",
    "试剂": "促进或引发转化、通常只提供非碳原子或化学计量辅助（RGT）",
    "催化剂": "催化量参与、反应前后不净消耗（CAT）",
    "溶剂": "反应介质，一般不按当量计（SOL）；若同时贡献碳骨架则改标起始物料/反应物（ChEMU）",
    "后处理": "淬灭、萃取、洗涤、干燥等后处理用物料（ORD WORKUP）",
    "内标": "分析定量用内标物（ORD INTERNAL_STANDARD）",
    "对照标准品": "定性/定量比对用 authentic standard，非反应投料（ORD AUTHENTIC_STANDARD）",
    "其他": "不便归类的投料（ORD UNSPECIFIED）",
    "产物": "本步目标产物，理论产量与收率的计算对象",
    "中间体": "分离得到、供后续步骤使用的中间产物（ICH Intermediate）",
    "副产物": "预期但非目标的副产化合物（ORD BYPRODUCT）",
    "副作用产物": "由副反应生成的非预期产物（ORD SIDE_PRODUCT）",
    "收率": "系统计算行：填产物实际质量后自动算收率",
}

# 参与化学计量（当量/限量/理论产量）的投料角色 + 计算目标产物
REACTIVE_ROLES = ("起始物料", "反应物", "试剂", "催化剂", "产物", "中间体", "副产物")
BASE_ROLES = ("起始物料", "反应物", "试剂")       # 可作为当量基准的行
LIMITING_ROLES = ("起始物料", "反应物", "试剂")   # 可参与限量试剂比较
NON_STOICH_ROLES = ("溶剂", "后处理", "内标", "对照标准品", "其他", YIELD_ROLE)


def split_tags(text: str | None) -> list[str]:
    """逗号分隔的角色/标签字符串 → 去重后的列表。"""
    if not text:
        return []
    out: list[str] = []
    for part in str(text).split(","):
        p = part.strip()
        if p and p not in out:
            out.append(p)
    return out


def join_tags(items) -> str:
    return ",".join(x for x in (items or []) if x)


def comp_name(row) -> str:
    """导出组成表的物质名：关联药剂名/手填标签 + 功能标签（若有）。"""
    d = dict(row)
    name = d.get("s_name") or d.get("label") or "（未关联药剂）"
    funcs = "、".join(split_tags(d.get("functions")))
    if d.get("impurity_class"):
        funcs = "、".join(x for x in (funcs, str(d["impurity_class"])) if x)
    return f"{name}（{funcs}）" if funcs else name


def role_sort_rank(role: str | None) -> int:
    """输出角色排底部，收率行最末；其余投料保持原顺序。"""
    if role == YIELD_ROLE:
        return 2
    if role in OUTPUT_ROLES:
        return 1
    return 0


# CASREACT 角色码（每组分单值；后处理/内标/对照品/未指定无对应码）
CASREACT_CODE: dict[str, str] = {
    "起始物料": "RCT", "反应物": "RCT", "试剂": "RGT", "催化剂": "CAT",
    "溶剂": "SOL", "产物": "PRO", "中间体": "PRO",
    "副产物": "PRO", "副作用产物": "PRO",
}
CASREACT_ROLES = frozenset(CASREACT_CODE.values())


def casreact_code(role: str | None) -> str:
    return CASREACT_CODE.get(role or "", "")


def expand_role_code(code: str | None) -> tuple[str, ...]:
    """CASREACT 角色码 / 组合检索码 → 本系统主角色集合。

    支持 RCT/RGT/CAT/SOL/PRO 及 /RRT（反应物或试剂）、/NPRO（非产物）。
    """
    key = (code or "").strip().upper().lstrip("/")
    if key in ("RRT",):
        return ("起始物料", "反应物", "试剂")
    pro = tuple(r for r, c in CASREACT_CODE.items() if c == "PRO")
    if key in ("NPRO",):
        return tuple(r for r in COMPONENT_ROLES if r not in pro)
    if key not in CASREACT_ROLES:
        raise ValueError(f"未知 CASREACT 角色码：{code}（可用 RCT/RGT/CAT/SOL/PRO/RRT/NPRO）")
    return tuple(r for r, c in CASREACT_CODE.items() if c == key)
