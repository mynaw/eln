/** GB 30000 / 危化品目录 / GB/T 37885-2019 词表（与 chemical_standards.py 同步）。 */

export const GHS_SIGNALS = ["危险", "警告"] as const;

export const GHS_H_CODES: Record<string, string> = {
  H200: "不稳定爆炸物",
  H201: "爆炸物；整体爆炸危险",
  H224: "极易燃液体和蒸气",
  H225: "高度易燃液体和蒸气",
  H226: "易燃液体和蒸气",
  H227: "可燃液体",
  H228: "易燃固体",
  H240: "加热可能爆炸",
  H241: "加热可能造成起火或爆炸危险",
  H242: "加热可能起火",
  H250: "暴露在空气中会自燃",
  H251: "自热；可能起火",
  H260: "遇水放出可自燃的易燃气体",
  H261: "遇水放出易燃气体",
  H270: "可能引起或加剧燃烧；氧化剂",
  H271: "可能引起燃烧或爆炸；强氧化剂",
  H272: "可能加剧燃烧；氧化剂",
  H290: "可能腐蚀金属",
  H300: "吞咽致命",
  H301: "吞咽有毒",
  H302: "吞咽有害",
  H310: "皮肤接触致命",
  H311: "皮肤接触有毒",
  H312: "皮肤接触有害",
  H314: "造成严重皮肤灼伤和眼损伤",
  H315: "造成皮肤刺激",
  H317: "可能造成皮肤过敏反应",
  H318: "造成严重眼损伤",
  H319: "造成严重眼刺激",
  H330: "吸入致命",
  H331: "吸入有毒",
  H332: "吸入有害",
  H334: "吸入可能导致过敏或哮喘病症状或呼吸困难",
  H335: "可能造成呼吸道刺激",
  H336: "可能造成昏昏欲睡或眩晕",
  H340: "可能造成遗传性缺陷",
  H341: "怀疑会造成遗传性缺陷",
  H350: "可能致癌",
  H351: "怀疑会致癌",
  H360: "可能对生育能力或胎儿造成伤害",
  H361: "怀疑对生育能力或胎儿造成伤害",
  H370: "会损害器官",
  H371: "可能损害器官",
  H372: "长期或反复接触会对器官造成损害",
  H373: "长期或反复接触可能损害器官",
  H400: "对水生生物毒性极大",
  H410: "对水生生物毒性极大并具有长期持续影响",
  H411: "对水生生物有毒并具有长期持续影响",
  H412: "对水生生物有害并具有长期持续影响",
  H413: "可能对水生生物造成长期持续有害影响",
  H420: "破坏公众健康和环境，危害臭氧层",
};

export const COMMON_GHS_CODES = [
  "H225", "H226", "H228", "H290", "H301", "H302", "H311", "H312",
  "H314", "H315", "H318", "H319", "H331", "H332", "H335", "H336",
  "H350", "H361", "H372", "H373", "H400", "H410", "H411", "H420",
] as const;

export const CONTROL_TYPES = [
  "易制毒一类", "易制毒二类", "易制毒三类", "易制爆", "剧毒", "普通危化品",
] as const;

/** GB/T 37885-2019 十个大类与一位大类代码 */
export const GB37885_CATEGORIES: ReadonlyArray<readonly [string, string]> = [
  ["基础无机化学试剂", "A"],
  ["基础有机化学试剂", "B"],
  ["高纯化学试剂", "C"],
  ["标准物质/标准样品和对照品", "D"],
  ["化学分析用化学试剂", "E"],
  ["仪器分析用化学试剂", "F"],
  ["生命科学用化学试剂", "G"],
  ["同位素化学试剂", "H"],
  ["专用化学试剂", "I"],
  ["其他化学试剂", "Q"],
];

export const LEGACY_CATEGORY_PREFIX: Record<string, readonly string[]> = {
  基础无机试剂: ["A"],
  基础有机试剂: ["B"],
  "高纯/专用试剂": ["C", "I"],
  "标准物质/对照品": ["D"],
  化学分析用试剂: ["E"],
  仪器分析用试剂: ["F"],
  生命科学用试剂: ["G"],
  同位素试剂: ["H"],
  其他试剂: ["Q"],
};

export function categoryPrefix(main: string | undefined): string {
  if (!main) return "";
  if (main in LEGACY_CATEGORY_PREFIX) return LEGACY_CATEGORY_PREFIX[main].join("/");
  return GB37885_CATEGORIES.find(([name]) => name === main)?.[1] ?? "";
}

export function formatGhsCodes(text: string | null | undefined): string {
  return String(text ?? "")
    .split(",")
    .map((s) => s.trim())
    .filter(Boolean)
    .map((c) => (GHS_H_CODES[c] ? `${c} ${GHS_H_CODES[c]}` : c))
    .join("；");
}

/** ICH Q3C 残留溶剂分级 */
export const ICH_SOLVENT_CLASSES = ["Class 1", "Class 2", "Class 3", "不适用"] as const;
export const ICH_SOLVENT_HINTS: Record<string, string> = {
  "Class 1": "应避免使用（已知致癌/高毒，如苯、四氯化碳、1,2-二氯乙烷）",
  "Class 2": "应限制使用（如甲醇、乙腈、THF、DMF、甲苯、二氯甲烷）",
  "Class 3": "低毒、可按 GMP 使用（如乙醇、乙酸乙酯、丙酮、异丙醇、水）",
  "不适用": "非溶剂或非 ICH Q3C 管辖物质",
};

/** ICH Q3A / Q3C / M7 杂质分类 */
export const ICH_IMPURITY_CLASSES = [
  "有机杂质(Q3A)", "无机杂质(Q3A)", "残留溶剂(Q3C)", "致突变杂质(M7)",
] as const;

/** RXNO / NameRxn 12 个顶层反应大类（Carey et al. 2006） */
export const RXNO_CLASSES: ReadonlyArray<readonly [string, string]> = [
  ["杂原子烷基化与芳基化", ""],
  ["酰化及相关过程", ""],
  ["碳-碳键形成", "RXNO:0000002"],
  ["杂环形成反应", "RXNO:0000349"],
  ["保护反应", "RXNO:0000078"],
  ["脱保护反应", "RXNO:0000203"],
  ["还原反应", ""],
  ["氧化反应", ""],
  ["官能团转换(FGI)", "RXNO:0000011"],
  ["官能团加成(FGA)", ""],
  ["拆分反应", ""],
  ["其它反应", ""],
];
