/** 药剂分类与反应组分角色词表（与 backend/vendor/elncore/reaction_roles.py 同步）。 */

/** 药剂主类别（单选，参考 GB/T 37885-2019） */
export const SAMPLE_MAIN_CATEGORIES = [
  "基础无机化学试剂", "基础有机化学试剂", "高纯化学试剂",
  "标准物质/标准样品和对照品", "化学分析用化学试剂", "仪器分析用化学试剂",
  "生命科学用化学试剂", "同位素化学试剂", "专用化学试剂", "其他化学试剂",
] as const;

/** 旧 9 类名称：仅用于解析既有记录 */
export const LEGACY_SAMPLE_MAIN_CATEGORIES = [
  "基础无机试剂", "基础有机试剂", "高纯/专用试剂", "标准物质/对照品",
  "化学分析用试剂", "仪器分析用试剂", "生命科学用试剂", "同位素试剂", "其他试剂",
] as const;

/** 功能标签（可多选，药剂与反应组分共用；与主类别互斥） */
export const FUNCTION_TAGS = [
  "起始物料/构建单元", "酸", "碱", "氧化剂", "还原剂", "催化剂", "配体",
  "溶剂", "共溶剂", "缩合剂", "活化剂", "卤化剂", "氟化剂", "保护基试剂",
  "脱水剂", "干燥剂", "淬灭剂", "螯合剂", "引发剂", "内标", "通用试剂", "其他用途",
] as const;

/** 反应组成主角色（单选，对齐 ORD / ICH Q11 / CASREACT） */
export const INPUT_ROLES = [
  "起始物料", "反应物", "试剂", "催化剂", "溶剂", "后处理", "内标", "对照标准品", "其他",
] as const;
export const OUTPUT_ROLES = ["产物", "中间体", "副产物", "副作用产物"] as const;
export const COMPONENT_ROLES = [...INPUT_ROLES, ...OUTPUT_ROLES] as const;
export const YIELD_ROLE = "收率";
/** 可作为当量基准 / 参与限量比较的投料角色 */
export const BASE_ROLES = ["起始物料", "反应物", "试剂"] as const;
/** 不参与化学计量（当量）计算的角色 */
export const NON_STOICH_ROLES = ["溶剂", "后处理", "内标", "对照标准品", "其他", YIELD_ROLE] as const;

export const ROLE_HINTS: Record<string, string> = {
  起始物料: "贡献目标分子核心结构片段的投料（ICH Q11；兼作溶剂时只标此角色）",
  反应物: "向产物贡献原子、被消耗的投料（ORD REACTANT）",
  试剂: "促进或引发转化、通常只提供非碳原子或化学计量辅助",
  催化剂: "催化量参与、反应前后不净消耗",
  溶剂: "反应介质，一般不按当量计；若贡献碳骨架则改标起始物料/反应物（ChEMU 优先级）",
  后处理: "淬灭、萃取、洗涤、干燥等后处理物料（ORD WORKUP）",
  内标: "分析定量用内标物",
  对照标准品: "定性/定量比对用标准品，非反应投料（ORD AUTHENTIC_STANDARD）",
  其他: "不便归类的投料",
  产物: "本步目标产物，理论产量与收率的计算对象",
  中间体: "分离得到、供后续步骤使用的中间产物",
  副产物: "预期但非目标的副产化合物（ORD BYPRODUCT）",
  副作用产物: "由副反应生成的非预期产物（ORD SIDE_PRODUCT）",
  收率: "系统计算行：填产物实际质量后自动算收率",
};

const MAIN_SET: ReadonlySet<string> = new Set([...SAMPLE_MAIN_CATEGORIES, ...LEGACY_SAMPLE_MAIN_CATEGORIES]);
const FUNC_SET: ReadonlySet<string> = new Set(FUNCTION_TAGS);

export function splitTags(text: string | null | undefined): string[] {
  const out: string[] = [];
  for (const raw of String(text ?? "").split(",")) {
    const s = raw.trim();
    if (s && !out.includes(s)) out.push(s);
  }
  return out;
}

/** 从 samples.roles（逗号分隔）里拆出主类别（单选）与功能标签（多选） */
export function sampleClassification(roles: string | null | undefined): {
  main: string;
  functions: string[];
  legacy: string[];
} {
  const tags = splitTags(roles);
  const main = tags.find((t) => MAIN_SET.has(t)) ?? "";
  const fns = tags.filter((t) => FUNC_SET.has(t));
  const legacy = tags.filter((t) => !MAIN_SET.has(t) && !FUNC_SET.has(t));
  return { main, functions: fns, legacy };
}

/** 列表/详情展示用：保留兼容顺序，旧标签也照常显示 */
export function displayRoleTags(roles: string | null | undefined): string[] {
  return splitTags(roles);
}

export function roleSortRank(role: string): number {
  if (role === YIELD_ROLE) return 2;
  if ((OUTPUT_ROLES as readonly string[]).includes(role)) return 1;
  return 0;
}

/** CASREACT 角色码映射（详情 title 提示用） */
export const CASREACT_CODE: Record<string, string> = {
  起始物料: "RCT", 反应物: "RCT", 试剂: "RGT", 催化剂: "CAT", 溶剂: "SOL",
  产物: "PRO", 中间体: "PRO", 副产物: "PRO", 副作用产物: "PRO",
};
