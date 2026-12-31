import { Download, FileArchive, FileText, FileType2, FolderOpen, Info, Loader2 } from "lucide-react";
import { useState } from "react";
import { api } from "../api";
import type { Collection } from "../api";
import type { Selection } from "../App";
import { Button } from "../ui";

type Kind = "docx" | "pdf" | "eln" | "isa" | "animl";

/** 设置 → 导出：矢量 DOCX / 矢量 PDF / .eln(RO-Crate) 标准包。 */
export default function ExportPanel({
  sel,
  collections,
}: {
  sel: Selection;
  collections: Collection[];
}) {
  const [busy, setBusy] = useState<Kind | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [saved, setSaved] = useState<{ filename: string; path: string; size: number } | null>(null);
  const [scope, setScope] = useState("all");
  const [batchKind, setBatchKind] = useState<"reaction" | "sample">("reaction");
  const [batchScope, setBatchScope] = useState("all");
  const [batchTitle, setBatchTitle] = useState("实验记录汇编");
  const [batchBusy, setBatchBusy] = useState(false);
  const [batchResult, setBatchResult] = useState<{ filename: string; count: number } | null>(null);

  // 切换批量类型时范围回到「全部」：药剂没有集合范围，反应也不沿用上一次药剂模式的状态
  const changeBatchKind = (next: "reaction" | "sample") => {
    setBatchKind(next);
    setBatchScope("all");
    setBatchResult(null);
    setErr(null);
  };

  const elnScope = scope === "all" ? undefined : collections.find((c) => String(c.id) === scope);
  const elnScopeName = scope === "all" ? "" : elnScope?.name ?? "所选";

  const doBatch = async () => {
    setBatchBusy(true); setErr(null); setBatchResult(null);
    try {
      // 药剂库与反应库各自按所选库过滤（all 为全库）
      const body = batchScope === "all"
        ? { kind: batchKind, title: batchTitle }
        : { kind: batchKind, collection_id: Number(batchScope), title: batchTitle };
      const r = await api.batchPdf(body);
      setBatchResult({ filename: r.filename, count: r.count });
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    } finally { setBatchBusy(false); }
  };

  // 直接让后端把文件写到 exports/，绕开 WebView2 不可靠的「另存为」对话框
  const doExport = async (kind: Kind) => {
    setBusy(kind);
    setErr(null);
    setSaved(null);
    try {
      const body = kind === "eln"
        ? { fmt: "eln", collection: scope }
        : { fmt: kind, kind: sel!.kind, oid: sel!.id };
      const r = await api.saveExport(body);
      setSaved(r);
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(null);
    }
  };

  const openFolder = async () => {
    try {
      await api.openExportsFolder();
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    }
  };

  const canRecord = !!sel;
  const recordLabel = sel
    ? `${sel.kind === "sample" ? "药剂" : "反应"} #${sel.id}`
    : "（未选中记录）";

  return (
    <div className="space-y-4 text-[12.5px]">
      <p className="text-faint">
        DOCX / PDF 为矢量导出；.eln 为 RO-Crate 1.1，另支持 ISA-Tab 与 AnIML 0.90。
      </p>

      {saved && (
        <div className="rounded-md border border-emerald-200 bg-emerald-50 px-3 py-2.5 text-[12px] leading-5 text-emerald-900">
          <div className="flex items-center gap-1.5 font-medium">
            <Info size={13} /> 已导出并保存到：
          </div>
          <code className="mt-1 block break-all rounded bg-white/70 px-2 py-1 font-mono text-[11px]">
            {saved.path}
          </code>
          <div className="mt-1.5 text-[11px] text-emerald-800">
            {saved.filename} · {(saved.size / 1024).toFixed(1)} KB
          </div>
          <Button variant="primary" onClick={() => void openFolder()}>
            <FolderOpen size={12} /> 打开所在文件夹
          </Button>
        </div>
      )}

      <div className="grid grid-cols-2 gap-2">
        <button
          disabled={!canRecord || !!busy}
          onClick={() => void doExport("docx")}
          className="flex flex-col items-center gap-1.5 rounded-lg border border-line bg-canvas px-2 py-3 text-center hover:border-accent-line disabled:opacity-40"
        >
          {busy === "docx" ? <Loader2 size={18} className="animate-spin" /> : <FileType2 size={18} className="text-accent" />}
          <span className="font-medium">DOCX</span>
          <span className="text-[10.5px] text-faint">{recordLabel} · 矢量</span>
        </button>
        <button
          disabled={!canRecord || !!busy}
          onClick={() => void doExport("pdf")}
          className="flex flex-col items-center gap-1.5 rounded-lg border border-line bg-canvas px-2 py-3 text-center hover:border-accent-line disabled:opacity-40"
        >
          {busy === "pdf" ? <Loader2 size={18} className="animate-spin" /> : <FileText size={18} className="text-accent" />}
          <span className="font-medium">PDF</span>
          <span className="text-[10.5px] text-faint">{recordLabel} · 矢量</span>
        </button>
      </div>

      <div className="grid grid-cols-2 gap-2">
        <button
          disabled={!canRecord || !!busy}
          onClick={() => void doExport("isa")}
          title="ISA-Tab 元数据 zip（i_ / s_ / a_）"
          className="flex flex-col items-center gap-1.5 rounded-lg border border-line bg-canvas px-2 py-3 text-center hover:border-accent-line disabled:opacity-40"
        >
          {busy === "isa" ? <Loader2 size={18} className="animate-spin" /> : <FileArchive size={18} className="text-accent" />}
          <span className="font-medium">ISA-Tab</span>
        </button>
        <button
          disabled={!canRecord || !!busy}
          onClick={() => void doExport("animl")}
          title="AnIML 0.90 核心 XML 元数据"
          className="flex flex-col items-center gap-1.5 rounded-lg border border-line bg-canvas px-2 py-3 text-center hover:border-accent-line disabled:opacity-40"
        >
          {busy === "animl" ? <Loader2 size={18} className="animate-spin" /> : <FileText size={18} className="text-accent" />}
          <span className="font-medium">AnIML 0.90</span>
        </button>
      </div>

      {!canRecord && (
        <div className="flex items-center gap-1.5 rounded-md bg-amber-50 px-2.5 py-2 text-[11.5px] text-amber-800">
          <Info size={12} /> 先在列表里选中一条药剂或反应，才能导出它的 DOCX / PDF。
        </div>
      )}

      <div className="rounded-lg border border-line px-3 py-2.5">
        <label className="mb-1.5 flex items-center gap-1.5 text-[11.5px] text-muted">
          <FileArchive size={12} /> .eln 导出范围
        </label>
        <select
          value={scope}
          onChange={(e) => setScope(e.target.value)}
          className="h-8 w-full rounded-md border border-line bg-surface px-2 text-[12px] outline-none focus:border-accent-line"
          data-testid="eln-scope"
        >
          <option value="all">整库（全部药剂与反应）</option>
          {collections.map((c) => (
            <option key={c.id} value={String(c.id)}>
              {c.kind === "sample" ? "药剂库" : "反应库"}：{c.name}
            </option>
          ))}
        </select>
        <p className="mt-1.5 text-[10.5px] leading-4 text-faint" data-testid="eln-scope-note">
          {scope === "all"
            ? "整库导出：全部药剂 + 全部反应。"
            : elnScope?.kind === "sample"
              ? `当前范围：${elnScopeName} 药剂库（仅导出该库药剂）。`
              : `当前范围：${elnScopeName} 反应库 + 关联药剂（跨所有药剂库）。`}
        </p>
        <div className="mt-2">
          <Button
            disabled={!!busy}
            onClick={() => void doExport("eln")}
          >
            {busy === "eln" ? <Loader2 size={12} className="animate-spin" /> : <Download size={12} />} 下载 .eln 包
          </Button>
        </div>
      </div>

      <div className="rounded-lg border border-line px-3 py-2.5">
        <label className="mb-1.5 flex items-center gap-1.5 text-[11.5px] text-muted">
          <FileText size={12} /> 批量 PDF 报告（目录 + 合并）
        </label>
        <div className="grid grid-cols-2 gap-2">
          <select value={batchKind} onChange={(e) => changeBatchKind(e.target.value as "reaction" | "sample")}
            data-testid="batch-kind"
            className="h-8 rounded-md border border-line bg-surface px-2 text-[12px] outline-none focus:border-accent-line">
            <option value="reaction">反应</option>
            <option value="sample">药剂</option>
          </select>
          {batchKind === "sample" ? (
            <select
              value="all"
              disabled
              data-testid="batch-scope"
              title="跨全部药剂库导出关联药剂"
              className="h-8 cursor-not-allowed rounded-md border border-line bg-canvas px-2 text-[12px] text-muted outline-none"
            >
              <option value="all">全库药剂（全部）</option>
            </select>
          ) : (
            <select value={batchScope} onChange={(e) => setBatchScope(e.target.value)}
              data-testid="batch-scope"
              className="h-8 rounded-md border border-line bg-surface px-2 text-[12px] outline-none focus:border-accent-line">
              <option value="all">全部反应</option>
              {collections.filter((c) => c.kind !== "sample").map((c) => (
                <option key={c.id} value={String(c.id)}>反应库：{c.name}</option>
              ))}
            </select>
          )}
        </div>
        {batchKind === "sample" ? (
          <p className="mt-1.5 text-[10.5px] leading-4 text-faint" data-testid="batch-sample-note">
            关联药剂跨所有药剂库导出，不受当前反应库筛选影响。
          </p>
        ) : (
          <p className="mt-1.5 text-[10.5px] leading-4 text-faint" data-testid="batch-reaction-note">
            批量 PDF 仅导出所选范围内的反应；也可在反应列表点「⋯」→ 多选导出反应，只导出勾选的几个。
          </p>
        )}
        <input value={batchTitle} onChange={(e) => setBatchTitle(e.target.value)}
          placeholder="报告标题"
          className="mt-2 h-8 w-full rounded-md border border-line bg-surface px-2 text-[12px] outline-none focus:border-accent-line" />
        <div className="mt-2 flex items-center gap-2">
          <Button onClick={() => void doBatch()} disabled={batchBusy || !!busy}>
            {batchBusy ? <Loader2 size={12} className="animate-spin" /> : <FileText size={12} />}
            {batchBusy ? "生成中…" : "生成批量报告"}
          </Button>
          {batchResult && (
            <span className="text-[11px] text-emerald-700">
              已保存 {batchResult.filename}（{batchResult.count} 条）
            </span>
          )}
          {batchResult && (
            <button type="button" onClick={() => void openFolder()}
              className="text-[11px] text-accent hover:underline">
              打开 exports 文件夹
            </button>
          )}
        </div>
        <p className="mt-1.5 text-[10.5px] leading-4 text-faint">
          一次最多 50 条。
        </p>
      </div>

      {err && <p className="text-[11.5px] text-red-600">{err}</p>}
      <p className="text-[10.5px] leading-4 text-faint">
        文件直接保存到数据目录 exports/，不弹保存窗口。
      </p>
    </div>
  );
}
