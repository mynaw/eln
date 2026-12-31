import { api, smilesUrl, structureUrl } from "../../api";
import type { Component } from "../../api";
import { Card } from "./Primitives";
import { BASE_ROLES, roleSortRank } from "../../roleutil";
import { ImageIcon, Pencil, Plus, RefreshCw, Trash2 } from "lucide-react";
import { useEffect, useRef, useState } from "react";

export function Components({
  rid,
  items,
  locked,
  onAdd,
  onEdit,
  onDelete,
  onRecalc,
  onRecalcEquiv,
  onYieldSaved,
}: {
  rid: number;
  items: Component[];
  locked: boolean;
  onAdd: () => void;
  onEdit: (c: Component) => void;
  onDelete: (cid: number) => void;
  onRecalc: (cid: number) => void;
  onRecalcEquiv: (cid: number) => void;
  onYieldSaved: () => void;
}) {
  // 产物/中间体/副产物排在列表下方，收率行最后；其余保持原顺序
  const roleOrder = roleSortRank;
  const sorted = [...items].sort((a, b) => roleOrder(a.role) - roleOrder(b.role) || a.id - b.id);

  const [showStructures, setShowStructures] = useState(false);
  // 摩尔质量 / 当量 / 用量 三列共用一套内联编辑状态
  const [editTarget, setEditTarget] = useState<{
    cid: number; field: "mw" | "equiv" | "amount";
  } | null>(null);
  const [editDraft, setEditDraft] = useState("");
  // 收率行三格：MW（存 mw）、质量（存 actual）、收率（后端按当量=1 基准行算）
  const [yieldMass, setYieldMass] = useState<Record<number, string>>({});
  const [yieldMw, setYieldMw] = useState<Record<number, string>>({});
  const [yieldResult, setYieldResult] = useState<Record<number, { pct: number | null; note: string }>>({});
  // 内联编辑的错误（非法输入 / PATCH 失败）：保留草稿与输入框，在卡片顶部下方明确提示
  const [inlineError, setInlineError] = useState<{ cid: number; message: string } | null>(null);
  // 防止同一格 Enter + 失焦重复提交（不同格仍可各自提交）
  const pendingRef = useRef<string | null>(null);

  // 刷新/切换记录后按库里的 MW + 质量重算收率，避免结果只在内存里
  useEffect(() => {
    let cancelled = false;
    const yieldRows = items.filter((c) => c.role === "收率" && c.mw != null && c.actual != null);
    Promise.all(yieldRows.map(async (c) => {
      try {
        const res = await api.computeYield(rid, { mass_g: c.actual, product_mw: c.mw });
        return [c.id, { pct: res.pct ?? null, note: res.note }] as const;
      } catch (e) {
        return [c.id, { pct: null, note: e instanceof Error ? e.message : String(e) }] as const;
      }
    })).then((pairs) => {
      if (!cancelled) setYieldResult(Object.fromEntries(pairs));
    });
    return () => { cancelled = true; };
  }, [rid, items]);

  const commitYield = async (c: Component) => {
    // 两个字段都优先取本地草稿，避免刚改的字段还没异步刷新就被旧 props 覆盖
    const massText = yieldMass[c.id] ?? (c.actual != null ? String(c.actual) : "");
    const mwText = yieldMw[c.id] ?? (c.mw != null ? String(c.mw) : "");
    const mass = massText.trim() === "" ? null : Number(massText);
    const mw = mwText.trim() === "" ? null : Number(mwText);
    if (
      (mass != null && (!Number.isFinite(mass) || mass < 0)) ||
      (mw != null && (!Number.isFinite(mw) || mw <= 0))
    ) {
      setYieldResult((r) => ({
        ...r, [c.id]: { pct: null, note: "质量/摩尔质量需为有效数字" },
      }));
      setInlineError({ cid: c.id, message: "收率：质量需为非负数字，摩尔质量需为正数" });
      return;
    }
    const pendingKey = `yield:${c.id}`;
    if (pendingRef.current === pendingKey) return;
    pendingRef.current = pendingKey;
    try {
      await api.patchComponent(c.id, { actual: mass, mw });
      const res = await api.computeYield(rid, { mass_g: mass, product_mw: mw });
      setYieldResult((r) => ({ ...r, [c.id]: { pct: res.pct ?? null, note: res.note } }));
      setInlineError((prev) => (prev?.cid === c.id ? null : prev));
      onYieldSaved();
    } catch (e) {
      const msg = e instanceof Error ? e.message : String(e);
      setYieldResult((r) => ({ ...r, [c.id]: { pct: null, note: msg } }));
      setInlineError({ cid: c.id, message: `收率保存失败：${msg}` });
    } finally {
      if (pendingRef.current === pendingKey) pendingRef.current = null;
    }
  };

  // 基准 = 第一条能算摩尔量的反应物/试剂（与后端 stoich.recalc 的选取一致）
  const baseId = (() => {
    const base = items.find((c) => (BASE_ROLES as readonly string[]).includes(c.role) && c.amount != null);
    return base?.id ?? null;
  })();

  const startEdit = (c: Component, field: "mw" | "equiv" | "amount") => {
    setEditTarget({ cid: c.id, field });
    setInlineError(null);
    if (field === "mw") {
      setEditDraft(c.mw != null ? String(c.mw) : c.s_mw != null ? String(c.s_mw) : "");
    } else if (field === "equiv") {
      setEditDraft(c.equivalents != null ? String(c.equivalents) : "");
    } else {
      setEditDraft(c.amount != null ? String(c.amount) : "");
    }
  };

  const cancelEdit = () => {
    setEditTarget(null);
    setInlineError(null);
  };

  const commitEdit = async (c: Component) => {
    const target = editTarget;
    if (!target) return;
    // 用量：数值 + 可选单位（g/mg/mmol/mol），默认沿用该行单位
    const parseAmount = (text: string): { amount: number; unit: string } | null => {
      const m = text.trim().match(/^([+-]?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)\s*([a-zA-Z\u4e00-\u9fa5]*)$/);
      if (!m) return null;
      const amount = Number(m[1]);
      if (!Number.isFinite(amount)) return null;
      const unitMap: Record<string, string> = {
        g: "g", 克: "g", mg: "mg", 毫克: "mg", kg: "kg", mmol: "mmol", mol: "mol",
      };
      const unit = unitMap[m[2].toLowerCase()] ?? c.unit ?? "g";
      return { amount, unit };
    };

    let patch: Record<string, unknown>;
    let afterSave: () => void;
    if (target.field === "mw") {
      const text = editDraft.trim();
      const val = text === "" ? null : Number(text);
      if (val != null && (!Number.isFinite(val) || val <= 0)) {
        setInlineError({ cid: c.id, message: "摩尔质量需为大于 0 的数字，或留空恢复库中值" });
        return; // 保留输入框与草稿，等待用户改正
      }
      patch = { mw: val };
      afterSave = () => {
        if (val != null) {
          // 改基准行分子量 → 重算全部；改其它行 → 只重算本行
          if (c.id === baseId) onRecalc(c.id); else onRecalcEquiv(c.id);
        } else onYieldSaved();
      };
    } else if (target.field === "equiv") {
      const text = editDraft.trim();
      const val = text === "" ? null : Number(text);
      if (val != null && (!Number.isFinite(val) || val < 0)) {
        setInlineError({ cid: c.id, message: "当量需为不小于 0 的数字，或留空" });
        return; // 保留输入框与草稿
      }
      patch = { equivalents: val };
      afterSave = () => {
        if (val != null) {
          if (c.id === baseId) onRecalc(c.id); else onRecalcEquiv(c.id);
        } else onYieldSaved();
      };
    } else {
      const parsed = parseAmount(editDraft);
      if (!parsed) {
        setInlineError({ cid: c.id, message: "用量格式不正确，请输入如 1.2 g、1200 mg 或 2.5 mmol" });
        return; // 保留输入框与草稿让用户改正
      }
      patch = parsed;
      afterSave = () => onRecalc(c.id);
    }

    const pendingKey = `${c.id}:${target.field}`;
    if (pendingRef.current === pendingKey) return;
    pendingRef.current = pendingKey;
    setInlineError(null);
    try {
      await api.patchComponent(c.id, patch);
      // 只有仍停在同一格时才收起输入框；异步返回不能把用户刚点开的新一格关掉
      setEditTarget((prev) =>
        prev && prev.cid === c.id && prev.field === target.field ? null : prev);
      afterSave();
    } catch (e) {
      // 保存失败：不清输入框、不静默回退，保留草稿并显示错误供重试
      setInlineError({
        cid: c.id,
        message: `保存失败：${e instanceof Error ? e.message : String(e)}`,
      });
    } finally {
      if (pendingRef.current === pendingKey) pendingRef.current = null;
    }
  };

  return (
    <Card
      title="反应组成"
      extra={`${items.length} 个`}
      className="mt-4"
      actions={
        !locked ? (
          <span className="ml-1 flex items-center gap-1">
            <button
              onClick={() => setShowStructures((v) => !v)}
              className={
                "flex items-center gap-0.5 rounded px-1 py-0.5 text-[11px] " +
                (showStructures ? "text-accent bg-accent-soft" : "text-faint hover:text-ink")
              }
              title={showStructures ? "隐藏结构列" : "显示结构列"}
            >
              <ImageIcon size={12} />
              结构
            </button>
            <button
              onClick={onAdd}
              className="flex items-center gap-0.5 rounded px-1 py-0.5 text-[11px] text-accent hover:bg-accent-soft"
            >
              <Plus size={12} />
              添加
            </button>
          </span>
        ) : null
      }
    >
      {items.length === 0 ? (
        <div className="text-[12px] text-faint">
          还没有组分，点右上「添加」把反应物和试剂列进来。
        </div>
      ) : (
        /* 窄详情栏（960 宽时约 288px）下表格也必须收在卡片内：
           物质列的编号/分子式允许折行截断，避免 nowrap 把最小宽度撑到视口外；
           勾选「结构」列后空间不足时仅表格内部横向滚动，不推动整页/主栏横向溢出。 */
        <div className="-mx-1 overflow-x-auto">
          <table className="w-full table-auto border-separate border-spacing-0 text-[12px]">
            <thead>
              <tr className="text-[10.5px] text-faint">
                <th className="min-w-[38px] whitespace-nowrap pb-1.5 pl-1 pr-1 text-left font-normal">角色</th>
                <th className="w-[260px] max-w-[260px] pb-1.5 pl-1 text-left font-normal">物质</th>
                {showStructures && <th className="whitespace-nowrap pb-1.5 text-left font-normal">结构</th>}
                <th className="min-w-[62px] whitespace-nowrap pb-1.5 pr-2 text-right font-normal" title="手动摩尔质量优先于关联药剂">摩尔质量</th>
                <th className="min-w-[48px] whitespace-nowrap pb-1.5 text-right font-normal">用量</th>
                <th className="min-w-[44px] whitespace-nowrap pb-1.5 text-right font-normal" title="由用量与摩尔质量换算（mmol）">摩尔量</th>
                <th className="min-w-[32px] whitespace-nowrap pb-1.5 text-right font-normal">当量</th>
                <th className="whitespace-nowrap pb-1.5" />
              </tr>
            </thead>
            <tbody>
              {sorted.map((c) => {
                const effMw = c.mw ?? c.s_mw;
                // 收率行：角色 + 摩尔质量（手填）+ 质量输入 + 收率结果（后端算，默认百分数不标%）
                if (c.role === "收率") {
                  const res = yieldResult[c.id];
                  return (
                    <tr key={c.id} className="group">
                      <td className="border-t border-line/60 py-1.5 pl-1 text-[11px] text-muted">
                        <span className="block whitespace-nowrap leading-tight">收率</span>
                      </td>
                      <td className="border-t border-line/60" />
                      {showStructures && <td className="border-t border-line/60" />}
                      <td className="whitespace-nowrap border-t border-line/60 py-1 pr-2 text-right">
                        <input
                          disabled={locked}
                          value={yieldMw[c.id] ?? (c.mw != null ? String(c.mw) : "")}
                          onChange={(e) => setYieldMw((d) => ({ ...d, [c.id]: e.target.value }))}
                          onBlur={() => void commitYield(c)}
                          onKeyDown={(e) => { if (e.key === "Enter") void commitYield(c); }}
                          placeholder="MW"
                          title="产物摩尔质量"
                          className="h-7 w-[62px] rounded border border-line bg-surface px-1 text-right font-mono text-[11px] tabular-nums outline-none focus:border-accent-line disabled:bg-transparent"
                        />
                      </td>
                      <td className="border-t border-line/60 py-1 pl-1">
                        <input
                          disabled={locked}
                          value={yieldMass[c.id] ?? (c.actual != null ? String(c.actual) : "")}
                          onChange={(e) => setYieldMass((d) => ({ ...d, [c.id]: e.target.value }))}
                          onBlur={() => void commitYield(c)}
                          onKeyDown={(e) => { if (e.key === "Enter") void commitYield(c); }}
                          placeholder="质量 g"
                          title="产物实际质量（克）"
                          className="h-7 w-[74px] rounded border border-line bg-surface px-1.5 font-mono text-[11.5px] tabular-nums outline-none focus:border-accent-line disabled:bg-transparent"
                        />
                      </td>
                      <td colSpan={2}
                        className="border-t border-line/60 py-1.5 pl-2 pr-1 text-[12px] tabular-nums"
                        title={res?.note ?? "以当量=1 的反应物为基准自动计算"}>
                        {res?.pct != null ? (
                          <span className="font-medium text-accent">{res.pct}</span>
                        ) : (
                          <span className="text-faint">{res?.note || "—"}</span>
                        )}
                      </td>
                      <td className="border-t border-line/60 py-1.5 pr-1 text-right">
                        {!locked && (
                          <button
                            onClick={() => onDelete(c.id)}
                            className="rounded p-1 text-faint hover:bg-red-50 hover:text-red-600"
                            title="删除收率行"
                          >
                            <Trash2 size={11} />
                          </button>
                        )}
                      </td>
                    </tr>
                  );
                }
                return (
                  <tr key={c.id} className="group">
                    <td className="border-t border-line/60 py-1.5 pl-1 text-[11px] text-muted">
                      <span className="block whitespace-nowrap leading-tight"
                            title={c.casreact_code ? `${c.role} · CASREACT ${c.casreact_code}` : c.role}>
                            {c.role}
                          </span>
                    </td>
                    <td className="w-[260px] max-w-[260px] border-t border-line/60 py-1.5 pl-1 pr-2">
                      {!c.s_name && c.label_is_smiles ? (
                        <div title={c.label || ""}>
                          <img
                            src={smilesUrl(c.label ?? "", 260, 120)}
                            alt="由反应式生成的结构"
                            loading="lazy"
                            className="h-14 w-[126px] object-contain"
                            data-testid="component-smiles-structure"
                          />
                          <div className="mt-0.5 text-[10px] leading-tight text-faint">
                            {c.ref_code ? `${c.ref_code} · ` : ""}来自反应式 · {c.mw != null ? `MW ${c.mw}` : (c.label ?? "").slice(0, 18)}
                          </div>
                        </div>
                      ) : (
                        <>
                          <div
                            className="line-clamp-2 break-all text-[12.5px] leading-snug"
                            title={c.s_name || c.label || ""}
                          >
                            {c.s_name || c.label || "（未关联药剂）"}
                          </div>
                          <div className="mt-0.5 line-clamp-1 break-all font-mono text-[10px] leading-tight text-faint"
                            title={[c.s_code, c.s_formula].filter(Boolean).join(" · ")}>
                            {[c.s_code, c.s_formula].filter(Boolean).join(" · ")}
                          </div>
                        </>
                      )}
                      {(c.impurity_class || c.casreact_code === "PRO" && c.is_desired_product === 1) && (
                        <div className="mt-0.5 flex flex-wrap gap-1">
                          {c.impurity_class && (
                            <span className="rounded bg-amber-50 px-1 py-0.5 text-[9.5px] leading-none text-amber-800 ring-1 ring-amber-200">
                              {c.impurity_class}
                            </span>
                          )}
                          {c.is_desired_product === 1 && (
                            <span className="rounded bg-emerald-50 px-1 py-0.5 text-[9.5px] leading-none text-emerald-800 ring-1 ring-emerald-200">
                              目标产物
                            </span>
                          )}
                        </div>
                      )}
                      {!!c.function_tags?.length && (
                        <div className="mt-0.5 flex flex-wrap gap-1">
                          {c.function_tags.map((tag) => (
                            <span key={tag}
                              className="rounded bg-accent-soft px-1 py-0.5 text-[9.5px] leading-none text-accent ring-1 ring-accent-line">
                              {tag}
                            </span>
                          ))}
                        </div>
                      )}
                    </td>
                    {showStructures && (
                      <td className="border-t border-line/60 py-1">
                        {c.sample_id && c.has_mol ? (
                          <img
                            src={structureUrl(c.sample_id, 220, 160)}
                            alt=""
                            loading="lazy"
                            className="h-12 w-16 object-contain"
                          />
                        ) : !c.s_name && c.label_is_smiles ? (
                          <img
                            src={smilesUrl(c.label ?? "", 220, 160)}
                            alt=""
                            loading="lazy"
                            className="h-12 w-16 object-contain"
                          />
                        ) : (
                          <span className="text-[10.5px] text-faint">—</span>
                        )}
                      </td>
                    )}
                    <td className="whitespace-nowrap border-t border-line/60 py-1 pr-2 text-right">
                      {editTarget?.cid === c.id && editTarget.field === "mw" && !locked ? (
                        <input
                          autoFocus
                          value={editDraft}
                          onChange={(e) => setEditDraft(e.target.value)}
                          onBlur={() => void commitEdit(c)}
                          onKeyDown={(e) => {
                            if (e.key === "Enter") void commitEdit(c);
                            if (e.key === "Escape") cancelEdit();
                          }}
                          className="h-7 w-[68px] rounded border border-accent-line bg-surface px-1 text-right font-mono text-[11px] tabular-nums outline-none"
                          placeholder="手动输入"
                          title={c.s_mw != null ? `库中药剂 ${c.s_mw}` : "手动输入摩尔质量"}
                        />
                      ) : (
                        <button
                          onClick={() => !locked && startEdit(c, "mw")}
                          disabled={locked}
                          className={
                            "w-full text-right font-mono tabular-nums " +
                            (locked ? "cursor-default" : "hover:text-accent") +
                            (c.mw != null ? " text-ink" : " text-muted")
                          }
                          title={locked ? (effMw != null ? String(effMw) : "—") :
                                 (c.s_mw != null ? `库中药剂 ${c.s_mw}，点击可改` : "点击输入摩尔质量")}
                        >
                          {effMw != null ? effMw : <span className="text-faint">—</span>}
                        </button>
                      )}
                    </td>
                    <td className="whitespace-nowrap border-t border-line/60 py-1 text-right tabular-nums text-muted">
                      {editTarget?.cid === c.id && editTarget.field === "amount" && !locked ? (
                        <input
                          autoFocus
                          value={editDraft}
                          onChange={(e) => setEditDraft(e.target.value)}
                          onBlur={() => void commitEdit(c)}
                          onKeyDown={(e) => {
                            if (e.key === "Enter") void commitEdit(c);
                            if (e.key === "Escape") cancelEdit();
                          }}
                          className="h-7 w-[76px] rounded border border-accent-line bg-surface px-1 text-right font-mono text-[11px] tabular-nums outline-none"
                          placeholder="0.56 g"
                          title="如 1.2 g / 1200 mg / 2.5 mmol；回车后按本行为基准重算其它行"
                        />
                      ) : (
                        <button
                          onClick={() => !locked && startEdit(c, "amount")}
                          disabled={locked}
                          className={
                            "w-full text-right font-mono tabular-nums " +
                            (locked ? "cursor-default" : "hover:text-accent") +
                            (c.amount != null ? "" : " text-faint")
                          }
                          title={locked ? (c.amount != null ? `${c.amount} ${c.unit ?? ""}` : "—") :
                                 (c.amount != null ? "点击可改，回车重算其它行" : "点击输入用量，如 1.2 g")}
                        >
                          {c.amount != null ? `${c.amount} ${c.unit ?? ""}` : <span className="text-faint">—</span>}
                        </button>
                      )}
                    </td>
                    <td className="whitespace-nowrap border-t border-line/60 py-1 text-right tabular-nums text-muted">
                      {c.mmol != null ? c.mmol.toFixed(2) : <span className="text-faint">—</span>}
                    </td>
                    <td className="whitespace-nowrap border-t border-line/60 py-1 text-right tabular-nums">
                      {editTarget?.cid === c.id && editTarget.field === "equiv" && !locked ? (
                        <input
                          autoFocus
                          value={editDraft}
                          onChange={(e) => setEditDraft(e.target.value)}
                          onBlur={() => void commitEdit(c)}
                          onKeyDown={(e) => {
                            if (e.key === "Enter") void commitEdit(c);
                            if (e.key === "Escape") cancelEdit();
                          }}
                          className="h-7 w-[52px] rounded border border-accent-line bg-surface px-1 text-right font-mono text-[11px] tabular-nums outline-none"
                          placeholder="当量"
                          title="改当量后自动重算本行用量"
                        />
                      ) : (
                        <button
                          onClick={() => !locked && startEdit(c, "equiv")}
                          disabled={locked}
                          className={
                            "w-full text-right font-mono tabular-nums " +
                            (locked ? "cursor-default" : "hover:text-accent") +
                            (c.equivalents != null ? " text-ink" : " text-faint")
                          }
                          title={locked ? (c.equivalents != null ? String(c.equivalents) : "—") :
                                 (c.equivalents != null ? "点击可改当量" : "点击输入当量")}
                        >
                          {c.equivalents != null ? c.equivalents : <span className="text-faint">—</span>}
                        </button>
                      )}
                    </td>
                    <td className="border-t border-line/60 py-1.5 pr-1 text-right">
                      {!locked && (
                        <span className="flex justify-end gap-0.5 opacity-0 transition-opacity group-hover:opacity-100">
                          {c.sample_id ? (
                            <button
                              onClick={() => onRecalc(c.id)}
                              className="rounded p-0.5 text-faint hover:bg-canvas hover:text-accent"
                              title="以此为基准重算其他行用量"
                            >
                              <RefreshCw size={11} />
                            </button>
                          ) : null}
                          <button
                            onClick={() => onEdit(c)}
                            className="rounded p-0.5 text-faint hover:bg-canvas hover:text-ink"
                            title="编辑（含实测值）"
                          >
                            <Pencil size={11} />
                          </button>
                          <button
                            onClick={() => onDelete(c.id)}
                            className="rounded p-0.5 text-faint hover:bg-red-50 hover:text-red-600"
                            title="删除"
                          >
                            <Trash2 size={11} />
                          </button>
                        </span>
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
      {inlineError && (() => {
        const row = items.find((c) => c.id === inlineError.cid);
        const who = row ? row.s_name || row.label || row.role : "";
        return (
          <div
            role="alert"
            data-testid="component-inline-error"
            className="mt-2 rounded-md border border-red-200 bg-red-50 px-2.5 py-2 text-[11.5px] leading-5 text-red-700"
          >
            {who ? `${who}：` : ""}{inlineError.message}
          </div>
        );
      })()}
    </Card>
  );
}
