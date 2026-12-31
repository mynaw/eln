import { useState } from "react";
import { Loader2, Search } from "lucide-react";
import { Dialog } from "../ui";
import { structureSearch, type StructureHit } from "../api";

type Mode = "substructure" | "similarity" | "exact" | "inchikey";

const MODES: { value: Mode; label: string; hint: string }[] = [
  { value: "substructure", label: "子结构", hint: "检索包含该骨架的药剂与反应（RDKit HasSubstructMatch）" },
  { value: "similarity", label: "相似度", hint: "Morgan 指纹 Tanimoto 相似度 ≥ 阈值" },
  { value: "exact", label: "精确结构", hint: "规范 SMILES 或 InChIKey 完全一致" },
  { value: "inchikey", label: "InChIKey", hint: "输入 14 位前缀或 27 位全码精确匹配" },
];

export default function StructureSearchDialog({
  onClose,
  onPick,
}: {
  onClose: () => void;
  onPick: (kind: "sample" | "reaction", id: number) => void;
}) {
  const [q, setQ] = useState("");
  const [mode, setMode] = useState<Mode>("substructure");
  const [threshold, setThreshold] = useState(0.6);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [hits, setHits] = useState<StructureHit[] | null>(null);

  const run = async (text = q, m = mode, th = threshold) => {
    if (!text.trim()) { setErr("请输入 SMILES、InChIKey 或 molfile"); return; }
    setBusy(true);
    setErr(null);
    try {
      const r = await structureSearch(text.trim(), m, th);
      setHits(r.items);
    } catch (e) {
      setErr(e instanceof Error ? e.message : "检索失败");
      setHits(null);
    } finally {
      setBusy(false);
    }
  };

  const currentMode = MODES.find((x) => x.value === mode)!;

  return (
    <Dialog
      title="结构检索"
      subtitle="按子结构 / 相似度 / 精确结构 / InChIKey 检索全部药剂与反应（本地 RDKit）"
      onClose={onClose}
      width="680px"
    >
      <div className="space-y-2.5">
        <div className="flex gap-1.5">
          <input
            data-testid="structure-search-input"
            value={q}
            onChange={(e) => setQ(e.target.value)}
            onKeyDown={(e) => { if (e.key === "Enter") void run(); }}
            placeholder="输入 SMILES / InChIKey，或粘贴 molfile"
            className="min-w-0 flex-1 rounded-md border border-line bg-surface px-2.5 py-1.5 font-mono text-[12px] outline-none focus:border-accent-line"
          />
          <button
            data-testid="structure-search-run"
            disabled={busy}
            onClick={() => void run()}
            className="flex shrink-0 items-center gap-1 rounded-md bg-accent px-3 py-1.5 text-[12px] text-white hover:opacity-90 disabled:opacity-50"
          >
            {busy ? <Loader2 size={13} className="animate-spin" /> : <Search size={13} />}
            检索
          </button>
        </div>
        <div className="flex flex-wrap items-center gap-2 text-[11.5px]">
          <select
            data-testid="structure-search-mode"
            value={mode}
            onChange={(e) => {
              const next = e.target.value as Mode;
              setMode(next);
              // 切换模式不自动重跑：避免当前输入与新模式不匹配时产生 400 噪音
            }}
            className="h-7 rounded-md border border-line bg-surface px-2 text-[11.5px] outline-none focus:border-accent-line"
          >
            {MODES.map((m) => <option key={m.value} value={m.value}>{m.label}</option>)}
          </select>
          <span className="text-faint">{currentMode.hint}</span>
          {mode === "similarity" && (
            <label className="ml-auto flex items-center gap-1 text-faint">
              阈值 {threshold.toFixed(2)}
              <input type="range" min="0.3" max="1" step="0.05" value={threshold}
                onChange={(e) => setThreshold(Number(e.target.value))}
                onMouseUp={() => { if (q.trim()) void run(q, mode, threshold); }}
                className="w-24 accent-accent" />
            </label>
          )}
        </div>
        <div className="flex flex-wrap gap-1.5 text-[10.5px] text-faint">
          <span>示例：</span>
          <button type="button" className="rounded bg-canvas px-1.5 py-0.5 hover:text-accent"
            onClick={() => { setMode("substructure"); setQ("O=c1cc[nH]c(=O)[nH]1"); void run("O=c1cc[nH]c(=O)[nH]1", "substructure", threshold); }}>
            尿嘧啶骨架
          </button>
          <button type="button" className="rounded bg-canvas px-1.5 py-0.5 hover:text-accent"
            onClick={() => { setMode("inchikey"); setQ("ISAKRJDGNUQOIC-UHFFFAOYSA-N"); void run("ISAKRJDGNUQOIC-UHFFFAOYSA-N", "inchikey", threshold); }}>
            ISAKRJDGNUQOIC（InChIKey）
          </button>
        </div>
        {err && <div className="rounded-md border border-red-200 bg-red-50 px-2.5 py-1.5 text-[11.5px] text-red-700">{err}</div>}
        {hits && (
          <div data-testid="structure-search-results" className="max-h-80 overflow-y-auto rounded-lg border border-line">
            {hits.length === 0 ? (
              <div className="py-8 text-center text-[12px] text-faint">没有匹配的结构</div>
            ) : (
              <table className="w-full text-left text-[12px]">
                <thead className="sticky top-0 bg-canvas text-[11px] text-muted">
                  <tr>
                    <th className="px-2 py-1.5 font-normal">类型</th>
                    <th className="px-2 py-1.5 font-normal">名称</th>
                    <th className="px-2 py-1.5 font-normal">结构 / InChIKey</th>
                    <th className="px-2 py-1.5 text-right font-normal">匹配</th>
                  </tr>
                </thead>
                <tbody>
                  {hits.map((h) => (
                    <tr key={`${h.kind}:${h.id}`}
                      onClick={() => onPick(h.kind, h.id)}
                      className="cursor-pointer border-t border-line/60 hover:bg-accent-soft/50">
                      <td className="px-2 py-1.5">
                        <span className={`rounded px-1 py-0.5 text-[10px] ${h.kind === "sample" ? "bg-emerald-50 text-emerald-700" : "bg-blue-50 text-blue-700"}`}>
                          {h.kind === "sample" ? "药剂" : "反应"}
                        </span>
                      </td>
                      <td className="max-w-[180px] truncate px-2 py-1.5" title={h.name}>
                        {h.name}{h.code ? <span className="ml-1 text-[10px] text-faint">{h.code}</span> : null}
                      </td>
                      <td className="max-w-[260px] truncate px-2 py-1.5 font-mono text-[10.5px] text-faint"
                        title={h.smiles || h.inchikey}>
                        {h.inchikey || h.smiles}
                      </td>
                      <td className="px-2 py-1.5 text-right font-mono text-[11px]">{h.score.toFixed(2)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>
        )}
      </div>
    </Dialog>
  );
}
