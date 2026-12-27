import { Check, Eye, Loader2, Plus, Trash2 } from "lucide-react";
import { useEffect, useState } from "react";
import { api, type ReactionDetail, type RTemplate, type Template } from "../api";
import { blockSeedText, reactionTemplateSeed } from "./rtemplate";
import { Button, Dialog, TextArea, TextField, useGuardedDialogClose } from "../ui";
import { MarkdownLite } from "./detail/MarkdownLite";

type Seed = RTemplate["components"][number];
type BlockSeed = RTemplate["blocks"][number];

/** 统一的模板管理：一个按钮进入，支持保存多个模板、查看任意模板、插入/应用与删除。 */
export default function TemplateManagerDialog({
  current,
  onClose,
  onPick,
  onApplied,
}: {
  current?: ReactionDetail;
  onClose: () => void;
  onPick: (content: string) => void;
  onApplied?: (id: number) => void;
}) {
  const [tab, setTab] = useState<"op" | "reaction">("op");
  const [opItems, setOpItems] = useState<Template[]>([]);
  const [rItems, setRItems] = useState<RTemplate[]>([]);
  const [viewOp, setViewOp] = useState<number | null>(null);
  const [viewR, setViewR] = useState<number | null>(null);
  const [applyId, setApplyId] = useState<number | null>(null);
  const [newTitle, setNewTitle] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  // 真实脏值：新建操作模板 / 新建（或另存）反应模板任一字段被改过即算
  const [opDirty, setOpDirty] = useState(false);
  const [rDirty, setRDirty] = useState(false);

  // 操作模板新建
  const [opName, setOpName] = useState("");
  const [opContent, setOpContent] = useState("");
  // 结构化反应模板新建 / 从当前反应另存
  const [rName, setRName] = useState("");
  const [rConditions, setRConditions] = useState("");
  const [rCompText, setRCompText] = useState("");
  const [rBlockText, setRBlockText] = useState("");

  const load = () => {
    void api.templates().then(setOpItems)
      .catch((e: unknown) => setErr(e instanceof Error ? e.message : String(e)));
    void api.rtemplates().then((r) => setRItems(r.items))
      .catch((e: unknown) => setErr(e instanceof Error ? e.message : String(e)));
  };
  useEffect(() => { load(); }, []);
  useEffect(() => {
    if (!current) return;
    const seed = reactionTemplateSeed(current);
    setRName(seed.name);
    setRConditions(seed.conditions);
    setRCompText(JSON.stringify(seed.components, null, 2));
    setRBlockText(JSON.stringify(seed.blocks, null, 2));
    setRDirty(false);
  }, [current]);

  const saveOp = async () => {
    if (!opName.trim() || !opContent.trim()) {
      setErr("模板名和内容不能为空");
      return;
    }
    setBusy(true); setErr(null);
    try {
      await api.addTemplate({ name: opName.trim(), content: opContent });
      setOpName(""); setOpContent("");
      setOpDirty(false);
      await api.templates().then(setOpItems);
    } catch (e) { setErr(e instanceof Error ? e.message : String(e)); }
    finally { setBusy(false); }
  };

  const saveReaction = async () => {
    if (!rName.trim()) { setErr("模板名不能为空"); return; }
    let comps: Seed[] = [], blocks: BlockSeed[] = [];
    try {
      comps = rCompText.trim() ? JSON.parse(rCompText) : [];
      blocks = rBlockText.trim() ? JSON.parse(rBlockText) : [];
    } catch { setErr("组分/步骤不是合法 JSON"); return; }
    setBusy(true); setErr(null);
    try {
      await api.addRTemplate({
        name: rName.trim(), conditions: rConditions.trim(), components: comps, blocks,
      });
      setRName(""); setRConditions(""); setRCompText(""); setRBlockText("");
      setRDirty(false);
      await api.rtemplates().then((r) => setRItems(r.items));
    } catch (e) { setErr(e instanceof Error ? e.message : String(e)); }
    finally { setBusy(false); }
  };

  const removeOp = async (id: number) => {
    if (!window.confirm("删除这个操作模板？")) return;
    setBusy(true); setErr(null);
    try {
      await api.deleteTemplate(id);
      setOpItems((prev) => prev.filter((t) => t.id !== id));
      if (viewOp === id) setViewOp(null);
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  const removeReaction = async (id: number) => {
    if (!window.confirm("删除这个反应模板？")) return;
    setBusy(true); setErr(null);
    try {
      await api.deleteRTemplate(id);
      setRItems((prev) => prev.filter((t) => t.id !== id));
      if (viewR === id) setViewR(null);
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  const applyReaction = async (id: number) => {
    if (!newTitle.trim()) { setErr("先填新反应标题"); return; }
    setBusy(true); setErr(null);
    try {
      const r = await api.applyRTemplate(id, { title: newTitle.trim() });
      onApplied?.(r.id);
      onClose();
    } catch (e) { setErr(e instanceof Error ? e.message : String(e)); }
    finally { setBusy(false); }
  };

  const dirty = opDirty || rDirty;
  const requestClose = useGuardedDialogClose({ dirty, busy, onClose });

  return (
    <Dialog
      title="模板管理"
      subtitle="保存多个模板，点击任意模板查看内容、插入操作或一键新建反应，也可删除"
      onClose={requestClose}
      dirty={dirty}
      busy={busy}
      width="720px"
      footer={<Button variant="ghost" onClick={requestClose} disabled={busy}>关闭</Button>}
    >
      <div className="space-y-3 text-[12.5px]">
        <div className="flex gap-2 border-b border-line pb-2">
          <Button variant={tab === "op" ? "primary" : "ghost"} onClick={() => setTab("op")}
            testId="tpl-tab-op">
            操作模板（{opItems.length}）
          </Button>
          <Button variant={tab === "reaction" ? "primary" : "ghost"} onClick={() => setTab("reaction")}
            testId="tpl-tab-reaction">
            反应模板（{rItems.length}）
          </Button>
        </div>

        {tab === "op" ? (
          <>
            <div className="max-h-[260px] space-y-1.5 overflow-y-auto">
              {opItems.length === 0 && (
                <div className="text-[12px] text-faint">还没有操作模板，在下方新建一条。</div>
              )}
              {opItems.map((t) => (
                <div key={t.id} className="rounded-lg border border-line px-3 py-2 hover:border-accent-line"
                  data-testid={`tpl-op-item-${t.id}`}>
                  <div className="flex items-center gap-1.5">
                    <button onClick={() => setViewOp(viewOp === t.id ? null : t.id)}
                      className="min-w-0 flex-1 truncate text-left font-medium hover:text-accent">
                      {t.name}
                    </button>
                    <Button className="h-7 px-2 text-[11px]" onClick={() => setViewOp(viewOp === t.id ? null : t.id)}
                      testId={`tpl-op-view-${t.id}`}>
                      <Eye size={11} /> 查看
                    </Button>
                    <Button variant="primary" className="h-7 px-2 text-[11px]"
                      onClick={() => { onPick(t.content); onClose(); }}
                      testId={`tpl-op-pick-${t.id}`}>
                      <Check size={11} /> 插入
                    </Button>
                    <button onClick={() => void removeOp(t.id)} className="rounded p-1 text-faint hover:text-red-600"
                      title="删除模板" data-testid={`tpl-op-del-${t.id}`}>
                      <Trash2 size={12} />
                    </button>
                  </div>
                  {viewOp === t.id ? (
                    <div className="mt-2 rounded border border-line bg-canvas p-2">
                      <MarkdownLite text={t.content} />
                    </div>
                  ) : (
                    <div className="mt-0.5 line-clamp-2 whitespace-pre-wrap text-[11px] leading-4 text-muted">
                      {t.content}
                    </div>
                  )}
                </div>
              ))}
            </div>
            <div className="border-t border-line pt-3">
              <div className="mb-2 text-[11.5px] font-medium text-muted">新建操作模板</div>
              <div className="grid gap-2">
                <TextField label="模板名" value={opName}
                  onChange={(v) => { setOpName(v); setOpDirty(true); }} />
                <TextArea label="内容" value={opContent}
                  onChange={(v) => { setOpContent(v); setOpDirty(true); }} rows={3} />
                <div className="flex justify-end">
                  <Button variant="primary" onClick={() => void saveOp()}
                    disabled={busy}
                    testId="tpl-op-save">
                    {busy ? <Loader2 size={12} className="animate-spin" /> : <Plus size={12} />}
                    保存模板
                  </Button>
                </div>
              </div>
            </div>
          </>
        ) : (
          <>
            <div className="max-h-[260px] space-y-1.5 overflow-y-auto">
              {rItems.length === 0 && (
                <div className="text-[12px] text-faint">还没有反应模板，在下方新建或从当前反应另存。</div>
              )}
              {rItems.map((t) => (
                <div key={t.id} className="rounded-lg border border-line px-3 py-2 hover:border-accent-line"
                  data-testid={`tpl-r-item-${t.id}`}>
                  <div className="flex items-center gap-1.5">
                    <button onClick={() => setViewR(viewR === t.id ? null : t.id)}
                      className="min-w-0 flex-1 truncate text-left font-medium hover:text-accent">
                      {t.name}
                    </button>
                    <span className="shrink-0 text-[10.5px] text-faint">
                      {t.components.length} 组分 · {t.blocks.length} 步骤
                    </span>
                    <Button className="h-7 px-2 text-[11px]" onClick={() => setViewR(viewR === t.id ? null : t.id)}
                      testId={`tpl-r-view-${t.id}`}>
                      <Eye size={11} /> 查看
                    </Button>
                    <Button variant="primary" className="h-7 px-2 text-[11px]"
                      onClick={() => setApplyId(applyId === t.id ? null : t.id)}
                      testId={`tpl-r-apply-${t.id}`}>
                      应用
                    </Button>
                    <button onClick={() => void removeReaction(t.id)} className="rounded p-1 text-faint hover:text-red-600"
                      title="删除模板" data-testid={`tpl-r-del-${t.id}`}>
                      <Trash2 size={12} />
                    </button>
                  </div>
                  {t.conditions && <div className="mt-0.5 truncate text-[11px] text-muted">{t.conditions}</div>}
                  {viewR === t.id && (
                    <div className="mt-2 space-y-1 rounded border border-line bg-canvas p-2 text-[11px] leading-5">
                      {t.conditions && <div><span className="text-faint">条件：</span>{t.conditions}</div>}
                      <div><span className="text-faint">组分：</span>
                        {t.components.length
                          ? t.components.map((c) => `${c.role}${c.label ? " " + c.label : ""}`).join("、")
                          : "无"}
                      </div>
                      <div><span className="text-faint">步骤：</span>
                        {t.blocks.length
                          ? t.blocks.map((b) => blockSeedText(b.content)).filter(Boolean).join("；")
                          : "无"}
                      </div>
                    </div>
                  )}
                  {applyId === t.id && (
                    <div className="mt-2 flex gap-2">
                      <input
                        value={newTitle}
                        onChange={(e) => setNewTitle(e.target.value)}
                        onKeyDown={(e) => { if (e.key === "Enter") void applyReaction(t.id); }}
                        placeholder="新反应标题"
                        className="h-8 min-w-0 flex-1 rounded border border-line bg-surface px-2 text-[12px] outline-none focus:border-accent-line"
                      />
                      <Button onClick={() => void applyReaction(t.id)} disabled={busy}>应用</Button>
                    </div>
                  )}
                </div>
              ))}
            </div>
            <div className="border-t border-line pt-3">
              <div className="mb-2 text-[11.5px] font-medium text-muted">
                {current ? "从当前反应另存为模板" : "新建反应模板"}
              </div>
              <div className="grid gap-2">
                <TextField label="模板名 *" value={rName}
                  onChange={(v) => { setRName(v); setRDirty(true); }} />
                <TextField label="条件" value={rConditions}
                  onChange={(v) => { setRConditions(v); setRDirty(true); }}
                  placeholder="如 Pd(PPh3)4, K2CO3, dioxane, 90℃" />
                <label className="block">
                  <span className="mb-1 block text-[11px] text-muted">组分（JSON 数组）</span>
                  <textarea value={rCompText}
                    onChange={(e) => { setRCompText(e.target.value); setRDirty(true); }} rows={4}
                    className="w-full rounded border border-line bg-surface px-2 py-1.5 font-mono text-[11px] outline-none focus:border-accent-line"
                    placeholder='[{"role":"反应物","label":"芳基溴","equivalents":1,"unit":"g"}]' />
                </label>
                <label className="block">
                  <span className="mb-1 block text-[11px] text-muted">步骤块（JSON 数组）</span>
                  <textarea value={rBlockText}
                    onChange={(e) => { setRBlockText(e.target.value); setRDirty(true); }} rows={3}
                    className="w-full rounded border border-line bg-surface px-2 py-1.5 font-mono text-[11px] outline-none focus:border-accent-line"
                    placeholder='[{"kind":"text","content":"氮气保护下加热"}]' />
                </label>
                <div className="flex justify-end">
                  <Button variant="primary" onClick={() => void saveReaction()} disabled={busy}
                    testId="tpl-r-save">
                    {busy ? <Loader2 size={12} className="animate-spin" /> : <Plus size={12} />}
                    保存模板
                  </Button>
                </div>
              </div>
            </div>
          </>
        )}
        {err && <p className="text-[11.5px] text-red-600">{err}</p>}
      </div>
    </Dialog>
  );
}
