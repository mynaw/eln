import {
  Check,
  Download,
  FileArchive,
  FlaskConical,
  FolderOpen,
  Loader2,
  MoreHorizontal,
  Plus,
  Printer,
  Send,
  Sparkles,
  TriangleAlert,
  Upload,
  X,
} from "lucide-react";
import { useEffect, useRef, useState, type CSSProperties } from "react";
import type { ReactNode } from "react";
import type { Collection, ReactionListItem, SampleListItem, SearchItem } from "../api";
import { api, parseRoles, structureUrl } from "../api";
import type { Selection, Tab } from "../App";
import StructureSearchDialog from "./StructureSearchDialog";
// 【临时隐藏 2026-12-30】扫码定位功能已注释，入口已删除
// // import ScanDialog from "./ScanDialog";
import BatchLabelDialog from "./BatchLabelDialog";
import SendSampleDialog from "./SendSampleDialog";
import type { BatchItem } from "./BatchLabelDialog";

type Props = {
  tab: Tab;
  onTab: (tab: Tab) => void;
  samples: SampleListItem[];
  reactions: ReactionListItem[];
  loading: boolean;
  error: string | null;
  searchError: string | null;
  sel: Selection;
  onSelect: (sel: Selection) => void;
  totals: { samples: number; reactions: number };
  onCreate: () => void;
  results: SearchItem[] | null;
  searching: boolean;
  onRetrySearch: () => void;
  collection: string;
  sampleLibs?: Collection[];
  tagFilter: string[];
  onTagFilter: (tags: string[]) => void;
  tagOptions: {
    samples: { name: string; color: string }[];
    reactions: { name: string; color: string }[];
  };
  query: string;
  onClearFilters: () => void;
  onChanged: () => void;
};

const keyOf = (kind: string, id: number) => `${kind}:${id}`;

type TagChip = { name: string; color: string };

export default function ListPane({
  tab,
  onTab,
  samples,
  reactions,
  loading,
  error,
  searchError,
  sel,
  onSelect,
  totals,
  onCreate,
  results,
  searching,
  onRetrySearch,
  collection,
  sampleLibs = [],
  tagFilter,
  onTagFilter,
  tagOptions,
  query,
  onClearFilters,
  onChanged,
}: Props) {
  const count = results ? results.length : tab === "samples" ? samples.length : reactions.length;
  const fileRef = useRef<HTMLInputElement | null>(null);
  const [menu, setMenu] = useState(false);
  const [structureOpen, setStructureOpen] = useState(false);
  // const [scanOpen, setScanOpen] = useState(false);
  const menuAnchor = useRef<HTMLSpanElement>(null);
  // 与导出菜单一致：固定定位并夹在视口内，避免被侧栏裁切
  const menuStyle = (): CSSProperties => {
    const rect = menuAnchor.current?.getBoundingClientRect();
    if (!rect) return { left: 8, top: 8 };
    return {
      left: Math.max(8, Math.min(rect.right - 256, window.innerWidth - 256 - 8)),
      top: Math.min(rect.bottom + 4, Math.max(8, window.innerHeight - 200)),
    };
  };
  const [busy, setBusy] = useState(false);
  const [picked, setPicked] = useState<Set<string>>(new Set());
  const [selectMode, setSelectMode] = useState(false);
  const [batch, setBatch] = useState<BatchItem[] | null>(null);
  const [exportBusy, setExportBusy] = useState<"pdf" | "eln" | null>(null);
  const [exportNote, setExportNote] = useState<{ ok: boolean; text: string; path?: string } | null>(null);
  const [sendSample, setSendSample] = useState<{ id: number; name: string; collection_id: number | null } | null>(null);
  const [importNote, setImportNote] = useState<{ ok: boolean; text: string } | null>(null);

  useEffect(() => {
    if (!importNote) return;
    const timer = setTimeout(() => setImportNote(null), 8000);
    return () => clearTimeout(timer);
  }, [importNote]);

  // 当前列表（检索结果优先），批量标签就按这个顺序出
  const currentItems: BatchItem[] = results
    ? results.map((r) => ({ kind: r.kind, id: r.id, name: r.title }))
    : tab === "samples"
      ? samples.map((s) => ({ kind: "sample" as const, id: s.id, name: s.name }))
      : reactions.map((r) => ({ kind: "reaction" as const, id: r.id, name: r.title }));

  // 换集合/换页签/换检索结果时，之前的勾选就没有意义了
  useEffect(() => {
    setPicked(new Set());
    setSelectMode(false);
    setExportNote(null);
  }, [tab, collection, results]);

  const togglePick = (kind: string, id: number) => {
    // 多选只作用于当前页签的记录类型；检索结果混有两类时不会误选另一类。
    if (kind !== (tab === "samples" ? "sample" : "reaction")) return;
    const key = keyOf(kind, id);
    setPicked((prev) => {
      const next = new Set(prev);
      if (next.has(key)) next.delete(key);
      else next.add(key);
      return next;
    });
  };

  const selectableItems = currentItems.filter(
    (x) => x.kind === (tab === "samples" ? "sample" : "reaction"));
  const pickedItems = selectableItems.filter((x) => picked.has(keyOf(x.kind, x.id)));
  const pickedReactionItems = pickedItems.filter((x) => x.kind === "reaction");

  const startMultiExport = () => {
    setMenu(false);
    setPicked(new Set());
    setExportNote(null);
    setSelectMode(true);
  };

  const exportSelectedReactions = async (fmt: "pdf" | "eln") => {
    const ids = pickedReactionItems.map((x) => x.id);
    if (!ids.length || exportBusy) return;
    if (ids.length > 50) {
      setExportNote({ ok: false, text: "多选导出一次最多 50 个反应，请减少勾选" });
      return;
    }
    setExportBusy(fmt);
    setExportNote(null);
    try {
      if (fmt === "pdf") {
        const r = await api.batchPdf({ kind: "reaction", ids, title: "实验记录汇编" });
        setExportNote({
          ok: true,
          text: `已导出 ${r.count} 个反应（合并 PDF）：${r.filename}`,
          path: r.path,
        });
      } else {
        const r = await api.saveExport({ fmt: "eln", ids });
        setExportNote({
          ok: true,
          text: `已导出 ${ids.length} 个反应（.eln 包，含关联药剂）：${r.filename}`,
          path: r.path,
        });
      }
      setSelectMode(false);
      setPicked(new Set());
    } catch (e) {
      setExportNote({ ok: false, text: e instanceof Error ? e.message : "导出失败" });
    } finally {
      setExportBusy(null);
    }
  };

  const openExportsFolder = async () => {
    try {
      await api.openExportsFolder();
    } catch (e) {
      setExportNote({ ok: false, text: e instanceof Error ? e.message : "打开 exports 文件夹失败" });
    }
  };

  const importLibrary = async (files: FileList | null) => {
    if (!files || !files.length) return;
    setBusy(true);
    setImportNote(null);
    try {
      const f = files[0];
      const b64 = await new Promise<string>((resolve, reject) => {
        const reader = new FileReader();
        reader.onload = () => resolve(String(reader.result));
        reader.onerror = () => reject(new Error("读文件失败"));
        reader.readAsDataURL(f);
      });
      // 导入到当前选中的药剂库（若选中的是全部药剂则归药剂默认库）
      const res = await api.importLibrary({
        name: f.name, b64,
        collection_id: /^\d+$/.test(collection) ? Number(collection) : undefined,
      });
      const targetLib =
        sampleLibs.find((c) => String(c.id) === collection)?.name
        ?? sampleLibs.find((c) => c.is_default)?.name;
      const extra = [
        res.skipped ? `跳过 ${res.skipped} 条` : "",
        res.structure_failed ? `${res.structure_failed} 条结构未解析` : "",
      ].filter(Boolean).join("，");
      setImportNote({
        ok: true,
        text: `已从 ${res.format.toUpperCase()} 导入 ${res.imported} 条`
          + (targetLib ? `到药剂库「${targetLib}」` : "")
          + (extra ? `（${extra}）` : ""),
      });
      onChanged();
    } catch (e) {
      setImportNote({ ok: false, text: e instanceof Error ? e.message : "导入失败" });
    } finally {
      setBusy(false);
      if (fileRef.current) fileRef.current.value = "";
    }
  };

  return (
    <section className="flex w-[384px] shrink-0 flex-col border-r border-line bg-surface">
      <div className="shrink-0 border-b border-line px-3 py-2.5">
        <div className="flex items-center gap-1 rounded-lg bg-canvas p-0.5">
          <TabButton active={tab === "samples"} onClick={() => onTab("samples")}>
            药剂
            <span className="ml-1 tabular-nums opacity-60">{totals.samples}</span>
          </TabButton>
          <TabButton active={tab === "reactions"} onClick={() => onTab("reactions")}>
            反应
            <span className="ml-1 tabular-nums opacity-60">{totals.reactions}</span>
          </TabButton>
          <div className="ml-auto flex items-center gap-1.5 pr-1 text-[10.5px] text-faint">
            {loading ? <Loader2 size={12} className="animate-spin" /> : null}
            <span className="tabular-nums">{count} 条</span>
            <button
              onClick={onCreate}
              className="flex items-center gap-0.5 rounded px-1 py-0.5 text-accent hover:bg-canvas"
              title={tab === "samples" ? "新建药剂" : "新建反应"}
            >
              <Plus size={12} />
              新建
            </button>
            <div className="relative">
              <span ref={menuAnchor} className="inline-block">
                <button
                  onClick={() => setMenu((v) => !v)}
                  className="rounded p-0.5 text-faint hover:bg-canvas hover:text-ink"
                  title="更多：导入导出与标签"
                >
                  {busy ? <Loader2 size={12} className="animate-spin" /> : <MoreHorizontal size={13} />}
                </button>
              </span>
              {menu && (
                <>
                  <div className="fixed inset-0 z-40" onClick={() => setMenu(false)} />
                  <div style={menuStyle()}
                    className="fixed z-50 w-64 overflow-hidden rounded-lg border border-line bg-surface shadow-lg">
{/* 【临时隐藏 2026-12-30】扫码定位入口已删除
                    <button
                      data-testid="menu-scan"
                      onClick={() => { setMenu(false); setScanOpen(true); }}
                      className="flex w-full items-center gap-1.5 px-3 py-2 text-left text-[12px] hover:bg-canvas"
                    >
                      <Printer size={12} /> 扫码定位（二维码/条码）
                    </button>
*/}

                    <button
                      data-testid="menu-structure-search"
                      onClick={() => {
                        setMenu(false);
                        setStructureOpen(true);
                      }}
                      className="flex w-full items-center gap-1.5 px-3 py-2 text-left text-[12px] hover:bg-canvas"
                    >
                      <Sparkles size={12} /> 结构检索（子结构/相似度）
                    </button>
                    {tab === "reactions" && (
                      <button
                        data-testid="menu-multi-export"
                        onClick={startMultiExport}
                        className="flex w-full items-center gap-1.5 px-3 py-2 text-left text-[12px] hover:bg-canvas"
                      >
                        <Download size={12} /> 多选导出反应（PDF / .eln）
                      </button>
                    )}
                    {tab === "samples" && (
                      <button
                        onClick={() => {
                          setMenu(false);
                          fileRef.current?.click();
                        }}
                        className="flex w-full items-center gap-1.5 px-3 py-2 text-left text-[12px] hover:bg-canvas"
                      >
                        <Upload size={12} /> 导入药剂库（SDF/CSV/Excel/SQLite）
                      </button>
                    )}
                    {/* 【2026-12-30 已删除】导出 SDF / 打印本列表标签 / 多选打印标签 */}
                  </div>
                </>
              )}
            </div>
            <input
              ref={fileRef}
              type="file"
              accept=".sdf,.sd,.mol,.smi,.smiles,.txt,.csv,.tsv,.xlsx,.xlsm,.json,.db,.sqlite,.sqlite3"
              hidden
              onChange={(e) => void importLibrary(e.target.files)}
            />
          </div>
        </div>

        {(() => {
          // 标签选项来自后端全量标签目录（不随当前筛选结果消失），
          // 已选中但当前 tab 无记录的标签也额外显示，保证可以取消/清除。
          const all: TagChip[] = [
            ...(tab === "samples" ? tagOptions.samples : tagOptions.reactions),
          ];
          for (const name of tagFilter) {
            if (!all.some((t) => t.name === name)) {
              all.push({ name, color: "#64748b" });
            }
          }
          if (!all.length) return null;
          return (
            <div className="flex flex-wrap items-center gap-1 border-b border-line px-3 py-1.5">
              <span className="mr-0.5 text-[10px] text-faint">标签</span>
              {all.map((t) => {
                const on = tagFilter.includes(t.name);
                return (
                  <button
                    key={t.name}
                    onClick={() => onTagFilter(on ? tagFilter.filter((x) => x !== t.name) : [...tagFilter, t.name])}
                    className="rounded-full border px-1.5 py-0.5 text-[10px] leading-none transition-colors"
                    style={{
                      borderColor: on ? t.color : "transparent",
                      backgroundColor: on ? t.color + "22" : t.color + "18",
                      color: t.color,
                      fontWeight: on ? 600 : 400,
                    }}
                    title={on ? `取消筛选「${t.name}」` : `筛选「${t.name}」`}
                  >
                    {t.name}
                  </button>
                );
              })}
              {tagFilter.length > 0 && (
                <button
                  onClick={() => onTagFilter([])}
                  className="ml-auto text-[10px] text-faint hover:text-accent"
                  title="清除标签筛选"
                >
                  清除
                </button>
              )}
            </div>
          );
        })()}

        {tab === "samples" && (
          <div className="border-b border-line px-3 py-1 text-[10.5px] text-faint">
            药剂库与反应库独立管理；反应可从全部药剂库选用药剂
          </div>
        )}

        {selectMode && (
          <div className="mt-1.5 flex items-center gap-1.5 rounded-md bg-accent-soft/70 px-2 py-1 text-[11px] text-accent">
            <span className="tabular-nums">已选 {pickedItems.length}</span>
            <button
              onClick={() => setPicked(new Set(selectableItems.map((x) => keyOf(x.kind, x.id))))}
              className="rounded px-1 py-0.5 hover:bg-surface"
            >
              全选
            </button>
            <button
              onClick={() => setPicked(new Set())}
              className="rounded px-1 py-0.5 hover:bg-surface"
            >
              清空
            </button>
            {tab === "reactions" ? (
              <div className="ml-auto flex items-center gap-1">
                <button
                  data-testid="multi-export-pdf"
                  disabled={pickedReactionItems.length === 0 || exportBusy !== null}
                  onClick={() => void exportSelectedReactions("pdf")}
                  title="将勾选的反应合并导出为一个 PDF（最多 50 条，含标签）"
                  className="flex items-center gap-0.5 rounded bg-accent px-1.5 py-0.5 font-medium text-white hover:bg-[#0b5f58] disabled:opacity-40"
                >
                  {exportBusy === "pdf"
                    ? <Loader2 size={10} className="animate-spin" />
                    : <Download size={10} />} 合并 PDF
                </button>
                <button
                  data-testid="multi-export-eln"
                  disabled={pickedReactionItems.length === 0 || exportBusy !== null}
                  onClick={() => void exportSelectedReactions("eln")}
                  title="把勾选的反应及关联药剂导出为 .eln 包（最多 50 条）"
                  className="flex items-center gap-0.5 rounded border border-accent-line bg-surface px-1.5 py-0.5 font-medium text-accent hover:bg-accent-soft disabled:opacity-40"
                >
                  {exportBusy === "eln"
                    ? <Loader2 size={10} className="animate-spin" />
                    : <FileArchive size={10} />} .eln
                </button>
              </div>
            ) : (
              <button
                disabled={pickedItems.length === 0}
                onClick={() => setBatch(pickedItems)}
                className="ml-auto flex items-center gap-0.5 rounded bg-accent px-1.5 py-0.5 font-medium text-white hover:bg-[#0b5f58] disabled:opacity-40"
              >
                <Printer size={10} /> 打印
              </button>
            )}
            <button
              onClick={() => {
                setSelectMode(false);
                setExportNote(null);
              }}
              className="rounded p-0.5 hover:bg-surface"
              title="退出多选"
            >
              <X size={12} />
            </button>
          </div>
        )}
      </div>

      <div className="min-h-0 flex-1 overflow-y-auto">
        {exportNote && (
          <div
            data-testid="multi-export-note"
            className={
              exportNote.ok
                ? "mx-3 mt-3 flex items-start gap-2 rounded-lg border border-emerald-200 bg-emerald-50 p-2.5 text-[11.5px] leading-5 text-emerald-800"
                : "mx-3 mt-3 flex items-start gap-2 rounded-lg border border-amber-200 bg-amber-50 p-2.5 text-[11.5px] leading-5 text-amber-800"
            }
          >
            <div className="min-w-0 flex-1">
              <div>{exportNote.text}</div>
              {exportNote.path && (
                <code className="mt-0.5 block break-all font-mono text-[10px] opacity-80">
                  {exportNote.path}
                </code>
              )}
            </div>
            {exportNote.ok && (
              <button
                type="button"
                onClick={() => void openExportsFolder()}
                className="flex shrink-0 items-center gap-0.5 text-accent hover:underline"
              >
                <FolderOpen size={11} /> 打开
              </button>
            )}
            <button
              type="button"
              onClick={() => setExportNote(null)}
              title="关闭"
              className="shrink-0 text-faint hover:text-ink"
            >
              <X size={11} />
            </button>
          </div>
        )}
        {importNote && (
          <div
            className={
              importNote.ok
                ? "mx-3 mt-3 rounded-lg border border-emerald-200 bg-emerald-50 p-2.5 text-[11.5px] leading-5 text-emerald-800"
                : "mx-3 mt-3 rounded-lg border border-amber-200 bg-amber-50 p-2.5 text-[11.5px] leading-5 text-amber-800"
            }
          >
            {importNote.text}
          </div>
        )}
        {searching && (
          <div className="flex items-center gap-2 px-3 py-2 text-[11.5px] text-faint">
            <Loader2 size={12} className="animate-spin" /> 检索中…
          </div>
        )}
        {error && (
          <div className="m-3 flex items-start gap-2 rounded-lg border border-amber-200 bg-amber-50 p-3 text-[12px] leading-5 text-amber-800">
            <TriangleAlert size={14} className="mt-0.5 shrink-0" />
            <span>读取失败：{error}</span>
          </div>
        )}

        {searchError && (
          <div
            role="alert"
            data-testid="search-error"
            className="m-3 rounded-lg border border-red-200 bg-red-50 p-3 text-[12px] leading-5 text-red-800"
          >
            <div className="flex items-start gap-2">
              <TriangleAlert size={14} className="mt-0.5 shrink-0" />
              <div className="min-w-0">
                <div>检索失败：{searchError}</div>
                <div className="mt-0.5 text-[11px] text-red-700/80">
                  这不是“没有匹配”，请检查服务或稍后重试。
                </div>
              </div>
            </div>
            <button
              onClick={onRetrySearch}
              data-testid="search-retry"
              className="mt-2 rounded-md border border-red-300 bg-surface px-2.5 py-1 text-[11.5px] text-red-700 hover:bg-red-50"
            >
              重试检索
            </button>
          </div>
        )}

        {!error && !searchError && !searching && !loading && count === 0 && (
          <div className="flex flex-col items-center gap-2 px-6 py-16 text-center">
            <Sparkles size={20} className="text-faint" strokeWidth={1.5} />
            {query || tagFilter.length ? (
              <>
                <div className="text-[12.5px] text-muted">没有匹配的记录</div>
                <div className="text-[11px] text-faint">
                  {query ? `搜索词「${query}」` : ""}
                  {query && tagFilter.length ? "、" : ""}
                  {tagFilter.length ? `标签 ${tagFilter.join("、")}` : ""} 过滤掉了全部记录
                </div>
                <button
                  onClick={onClearFilters}
                  className="mt-1 rounded-md border border-accent-line bg-accent-soft px-2.5 py-1 text-[11.5px] text-accent hover:bg-accent/15"
                >
                  清除筛选
                </button>
              </>
            ) : (
              <div className="text-[12.5px] text-muted">这个集合下还没有记录</div>
            )}
          </div>
        )}

        {results &&
          results.map((r) => {
            const checked = picked.has(keyOf(r.kind, r.id));
            const active = !selectMode && sel?.kind === r.kind && sel.id === r.id;
            return (
              <div
                key={`${r.kind}-${r.id}`}
                role="button"
                tabIndex={0}
                onClick={() =>
                  selectMode ? togglePick(r.kind, r.id) : onSelect({ kind: r.kind, id: r.id })
                }
                onKeyDown={(e) => {
                  if (e.key === "Enter") onSelect({ kind: r.kind, id: r.id });
                }}
                className={
                  "flex w-full cursor-pointer items-start gap-2 border-b border-line/60 px-3 py-2.5 text-left transition-colors " +
                  (checked || active ? "bg-accent-soft" : "hover:bg-canvas/70")
                }
              >
                {selectMode && <CheckBox on={checked} />}
                <span className="mt-0.5 shrink-0 rounded bg-canvas px-1 py-0.5 text-[10px] text-muted">
                  {r.kind === "sample" ? "药剂" : "反应"}
                </span>
                <span className="min-w-0 flex-1">
                  <span className="block truncate text-[12.5px]">{r.title}</span>
                  <span className="mt-0.5 block truncate text-[10.5px] text-faint">{r.sub}</span>
                </span>
                {r.score != null && (
                  <span className="shrink-0 text-[10.5px] tabular-nums text-accent">
                    {r.score.toFixed(2)}
                  </span>
                )}
              </div>
            );
          })}

        {!results &&
          tab === "samples" &&
          samples.map((s) => {
            const checked = picked.has(keyOf("sample", s.id));
            const active = !selectMode && sel?.kind === "sample" && sel.id === s.id;
            return (
              <div
                key={s.id}
                role="button"
                tabIndex={0}
                onClick={() =>
                  selectMode ? togglePick("sample", s.id) : onSelect({ kind: "sample", id: s.id })
                }
                onKeyDown={(e) => {
                  if (e.key === "Enter") onSelect({ kind: "sample", id: s.id });
                }}
                className={
                  "group flex w-full cursor-pointer items-center gap-3 border-b border-line/60 px-3 py-2.5 text-left transition-colors " +
                  (checked || active ? "bg-accent-soft" : "hover:bg-canvas/70")
                }
              >
                {selectMode && <CheckBox on={checked} />}
                <div
                  className={
                    "flex h-11 w-14 shrink-0 items-center justify-center overflow-hidden rounded-md border " +
                    (active ? "border-accent-line bg-surface" : "border-line bg-surface")
                  }
                >
                  {s.has_mol ? (
                    <img
                      src={structureUrl(s.id, 112, 88)}
                      alt=""
                      loading="lazy"
                      className="h-full w-full object-contain"
                    />
                  ) : (
                    <FlaskConical size={14} className="text-faint" strokeWidth={1.6} />
                  )}
                </div>
                <div className="min-w-0 flex-1">
                  <div className="flex items-baseline gap-2">
                    <span
                      className={
                        "truncate text-[13px] " + (active ? "font-medium text-accent" : "text-ink")
                      }
                    >
                      {s.name}
                    </span>
                    <span className="ml-auto shrink-0 text-[10.5px] tabular-nums text-faint">
                      {s.mw ? s.mw.toFixed(1) : ""}
                    </span>
                  </div>
                  {s.name_en && (
                    <div className="truncate text-[10.5px] leading-tight text-faint" title={s.name_en}>
                      {s.name_en}
                    </div>
                  )}
                  <div className="mt-0.5 flex items-center gap-1.5 text-[11px] text-muted">
                    {s.code && <span className="font-mono text-[10.5px]">{s.code}</span>}
                    {s.code && (s.formula || s.state || parseRoles(s.roles).length) && (
                      <span className="text-line">·</span>
                    )}
                    {parseRoles(s.roles).length > 0 && (
                      <span className="shrink-0 rounded bg-accent-soft px-1 py-px text-[10px] text-accent">
                        {parseRoles(s.roles).join("/")}
                      </span>
                    )}
                    {s.formula && <span className="truncate">{s.formula}</span>}
                    {s.state && <span className="truncate">· {s.state}</span>}
                  </div>
                </div>
                {sampleLibs.length > 1 && (
                  <button
                    type="button"
                    data-testid="sample-send"
                    title="复制并发送到其它药剂库"
                    onClick={(e) => {
                      e.stopPropagation();
                      setSendSample({ id: s.id, name: s.name, collection_id: s.collection_id });
                    }}
                    className="shrink-0 rounded p-1 text-faint opacity-60 hover:bg-surface hover:text-accent group-hover:opacity-100"
                  >
                    <Send size={12} />
                  </button>
                )}
              </div>
            );
          })}

        {!results &&
          tab === "reactions" &&
          reactions.map((r) => {
            const checked = picked.has(keyOf("reaction", r.id));
            const active = !selectMode && sel?.kind === "reaction" && sel.id === r.id;
            return (
              <div
                key={r.id}
                role="button"
                tabIndex={0}
                onClick={() =>
                  selectMode
                    ? togglePick("reaction", r.id)
                    : onSelect({ kind: "reaction", id: r.id })
                }
                onKeyDown={(e) => {
                  if (e.key === "Enter") onSelect({ kind: "reaction", id: r.id });
                }}
                className={
                  "flex w-full cursor-pointer items-start gap-2 border-b border-line/60 px-3.5 py-2.5 text-left transition-colors " +
                  (checked || active ? "bg-accent-soft" : "hover:bg-canvas/70")
                }
              >
                {selectMode && <CheckBox on={checked} />}
                <div className="min-w-0 flex-1">
                  <div className="flex items-baseline gap-2">
                    {r.code && (
                      <span
                        className={
                          "shrink-0 rounded px-1.5 py-0.5 font-mono text-[10px] " +
                          (active ? "bg-surface text-accent" : "bg-canvas text-muted")
                        }
                      >
                        {r.code}
                      </span>
                    )}
                    <span
                      className={
                        "truncate text-[13px] " + (active ? "font-medium text-accent" : "text-ink")
                      }
                    >
                      {r.title}
                    </span>
                    <span className="ml-auto shrink-0 text-[11px] tabular-nums text-muted">
                      {r.yield_pct != null ? `${Math.round(r.yield_pct)}%` : ""}
                    </span>
                  </div>
                  <div className="mt-1 flex items-center gap-2 text-[11px] text-faint">
                    <span>{r.n_comps} 个组分</span>
                    {r.n_atts > 0 && <span>· {r.n_atts} 个附件</span>}
                    {r.locked ? <span className="text-accent">· 已定稿</span> : null}
                  </div>
                </div>
              </div>
            );
          })}
      </div>

      {sendSample && (
        <SendSampleDialog
          sampleId={sendSample.id}
          sampleName={sendSample.name}
          currentCollectionId={sendSample.collection_id}
          libraries={sampleLibs}
          onClose={() => setSendSample(null)}
          onSent={(_newId, targetName) => {
            setSendSample(null);
            setImportNote({ ok: true, text: `已复制到药剂库「${targetName}」，原药剂保留` });
            onChanged();
          }}
        />
      )}
      {batch && <BatchLabelDialog items={batch} onClose={() => setBatch(null)} />}
{/* 【临时隐藏 2026-12-30】扫码定位弹窗已注释
      {scanOpen && (
        <ScanDialog defaultKind={tab === "samples" ? "sample" : "reaction"} onClose={() => setScanOpen(false)}
          onPick={(kind, id) => onSelect({ kind, id })} />
      )}
*/}

      {structureOpen && (
        <StructureSearchDialog
          onClose={() => setStructureOpen(false)}
          onPick={(kind, id) => {
            setStructureOpen(false);
            onSelect({ kind, id });
          }}
        />
      )}
    </section>
  );
}

function CheckBox({ on }: { on: boolean }) {
  return (
    <span
      className={
        "mt-0.5 flex h-4 w-4 shrink-0 items-center justify-center rounded border transition-colors " +
        (on ? "border-accent bg-accent text-white" : "border-line bg-surface")
      }
    >
      {on && <Check size={11} strokeWidth={3} />}
    </span>
  );
}

function TabButton({
  active,
  onClick,
  children,
}: {
  active: boolean;
  onClick: () => void;
  children: ReactNode;
}) {
  return (
    <button
      onClick={onClick}
      className={
        "flex flex-1 items-center justify-center gap-0.5 rounded-[6px] px-2 py-1.5 text-[12px] transition-colors " +
        (active
          ? "bg-surface font-medium text-ink shadow-[0_1px_2px_rgba(16,24,40,0.06)]"
          : "text-muted hover:text-ink")
      }
    >
      {children}
    </button>
  );
}
