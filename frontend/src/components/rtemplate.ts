import type { Component, ReactionDetail, RTemplate } from "../api";

export type RTemplateBlockSeed = RTemplate["blocks"][number];

/**
 * 当前反应 → 反应模板种子。
 * 笔记块保留完整 content 对象（text 的 md、chem 的 smiles/caption、step 的
 * title/time/body/done、table 的 cols/rows、calc 的 expr/note），避免「另存为模板」
 * 再「应用」后非文本块丢内容（之前只取 md/body/title 拼字符串）。
 */
export function reactionTemplateSeed(d: ReactionDetail): {
  name: string;
  conditions: string;
  components: RTemplate["components"];
  blocks: RTemplateBlockSeed[];
} {
  return {
    name: `${d.record.title || "反应"} · 模板`,
    conditions: d.record.conditions || "",
    components: d.comps.map((c: Component) => ({
      role: c.role,
      sample_id: c.sample_id,
      label: c.label || c.s_name || "",
      equivalents: c.equivalents,
      amount: c.amount,
      unit: c.unit,
    })),
    blocks: d.blocks.map((b) => ({
      kind: b.kind,
      content: { ...(b.content ?? {}) } as Record<string, unknown>,
    })),
  };
}

/** 模板步骤块摘要文本（content 兼容旧版纯字符串与新版完整对象）。 */
export function blockSeedText(content: unknown): string {
  if (typeof content === "string") return content;
  if (content && typeof content === "object") {
    const o = content as Record<string, unknown>;
    // 步骤块带用时（与界面一致）：标题（2 h）
    if (o.title && o.time) return `${String(o.title)}（${String(o.time)}）`;
    const v = o.md ?? o.smiles ?? o.title ?? o.expr ?? o.body ?? "";
    return String(v ?? "");
  }
  return "";
}
