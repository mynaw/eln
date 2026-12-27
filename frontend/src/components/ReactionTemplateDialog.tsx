import { CopyPlus, Loader2, Play, Plus, Trash2 } from "lucide-react";
import { useEffect, useState, type ReactNode } from "react";
import { api, type ReactionDetail, type RTemplate } from "../api";
import { reactionTemplateSeed } from "./rtemplate";
import { Button, Dialog, TextField, useGuardedDialogClose } from "../ui";

type Seed = RTemplate["components"][number];
type BlockSeed = RTemplate["blocks"][number];

/**
 * 结构化反应模板：一键建反应 / 从当前反应另存。
 * extraActions 为扩展插槽（后续功能可挂按钮，如「应用后自动算当量」）。
 */
export default function ReactionTemplateDialog({
  current,
  onClose,
  onApplied,
  extraActions,
}: {
  current?: ReactionDetail;
  onClose: () => void;
  onApplied: (id: number) => void;
  extraActions?: ReactNode;
}) {
  const [items, setItems] = useState<RTemplate[]>([]);
  const [mode, setMode] = useState<"list" | "create">(current ? "create" : "list");
  const [name, setName] = useState("");
  const [conditions, setConditions] = useState("");
  const [compText, setCompText] = useState("");
  const [blockText, setBlockText] = useState("");
  const [applyId, setApplyId] = useState<number | null>(null);
  const [title, setTitle] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [dirty, setDirty] = useState(false);

  const load = () =>
    api.rtemplates().then((r) => setItems(r.items))
      .catch((e: unknown) => setErr(e instanceof Error ? e.message : String(e)));

  useEffect(() => { void load(); }, []);
  useEffect(() => {
    if (current) {
      const seed = reactionTemplateSeed(current);
      setName(seed.name); setConditions(seed.conditions);
      setCompText(JSON.stringify(seed.components, null, 2));
      setBlockText(JSON.stringify(seed.blocks, null, 2));
      setDirty(false);
    }
  }, [current]);

  const save = async () => {
    if (!name.trim()) { setErr("模板名不能为空"); return; }
    let comps: Seed[] = [], blocks: BlockSeed[] = [];
    try {
      comps = compText.trim() ? JSON.parse(compText) : [];
      blocks = blockText.trim() ? JSON.parse(blockText) : [];
    } catch { setErr("组分/步骤不是合法 JSON"); return; }
    setBusy(true); setErr(null);
    try {
      await api.addRTemplate({ name: name.trim(), conditions: conditions.trim(), components: comps, blocks });
      setName(""); setCompText(""); setBlockText(""); setConditions("");
      setDirty(false);
      setMode("list");
      await load();
    } catch (e) { setErr(e instanceof Error ? e.message : String(e)); }
    finally { setBusy(false); }
  };

  const apply = async (id: number) => {
    if (!title.trim()) { setErr("先填新反应标题"); return; }
    setBusy(true); setErr(null);
    try {
      const r = await api.applyRTemplate(id, { title: title.trim() });
      onApplied(r.id);
    } catch (e) { setErr(e instanceof Error ? e.message : String(e)); }
    finally { setBusy(false); }
  };

  const remove = async (id: number) => {
    if (!window.confirm("删除这个反应模板？")) return;
    setBusy(true); setErr(null);
    try {
      await api.deleteRTemplate(id);
      setItems((prev) => prev.filter((t) => t.id !== id));
      if (applyId === id) setApplyId(null);
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  const requestClose = useGuardedDialogClose({ dirty, busy, onClose });

  return (
    <Dialog
      title="反应模板"
      subtitle={current ? "从当前反应另存为可复用的结构化模板" : "一键建好反应、组分、条件与步骤"}
      onClose={requestClose}
      dirty={dirty}
      busy={busy}
      width="700px"
      footer={<span className="flex items-center gap-2">
        {extraActions}
        <Button variant="ghost" onClick={requestClose} disabled={busy}>关闭</Button>
        {mode === "create" && (
          <Button onClick={() => void save()} disabled={busy}>
            {busy ? <Loader2 size={12} className="animate-spin" /> : <Plus size={12} />}
            保存模板
          </Button>
        )}
      </span>}
    >
      <div className="space-y-3 text-[12.5px]">
        {!current && (
          <div className="flex gap-2">
            <Button variant={mode === "list" ? "primary" : "ghost"} onClick={() => setMode("list")}>模板列表</Button>
            <Button variant={mode === "create" ? "primary" : "ghost"} onClick={() => setMode("create")}>
              <CopyPlus size={12} /> 新建模板
            </Button>
          </div>
        )}

        {mode === "list" ? (
          <>
            <div className="max-h-[260px] space-y-1.5 overflow-y-auto">
              {items.length === 0 && <div className="text-[12px] text-faint">还没有反应模板。</div>}
              {items.map((t) => (
                <div key={t.id} className="rounded-lg border border-line px-3 py-2">
                  <div className="flex items-center gap-2">
                    <button
                      onClick={() => setApplyId(applyId === t.id ? null : t.id)}
                      className="min-w-0 flex-1 text-left text-[12.5px] font-medium hover:text-accent"
                    >
                      {t.name}
                    </button>
                    <span className="text-[10.5px] text-faint">{t.components.length} 组分 · {t.blocks.length} 步骤</span>
                    <button onClick={() => void remove(t.id)} className="rounded p-1 text-faint hover:text-red-600" title="删除模板">
                      <Trash2 size={11} />
                    </button>
                  </div>
                  {t.conditions && <div className="mt-0.5 truncate text-[11px] text-muted">{t.conditions}</div>}
                  {applyId === t.id && (
                    <div className="mt-2 flex gap-2">
                      <input
                        value={title}
                        onChange={(e) => { setTitle(e.target.value); setDirty(true); }}
                        onKeyDown={(e) => { if (e.key === "Enter") void apply(t.id); }}
                        placeholder="新反应标题"
                        className="h-8 min-w-0 flex-1 rounded border border-line bg-surface px-2 text-[12px] outline-none focus:border-accent-line"
                      />
                      <Button onClick={() => void apply(t.id)} disabled={busy}>
                        <Play size={12} /> 应用
                      </Button>
                    </div>
                  )}
                </div>
              ))}
            </div>
          </>
        ) : (
          <>
            <TextField label="模板名 *" value={name}
              onChange={(v) => { setName(v); setDirty(true); }} />
            <TextField label="条件" value={conditions}
              onChange={(v) => { setConditions(v); setDirty(true); }} placeholder="如 Pd(PPh3)4, K2CO3, dioxane, 90℃" />
            <label className="block">
              <span className="mb-1 block text-[11px] text-muted">组分（JSON 数组：role / sample_id / label / equivalents / amount / unit）</span>
              <textarea
                value={compText}
                onChange={(e) => { setCompText(e.target.value); setDirty(true); }}
                rows={5}
                className="w-full rounded border border-line bg-surface px-2 py-1.5 font-mono text-[11px] outline-none focus:border-accent-line"
                placeholder='[{"role":"反应物","label":"芳基溴","equivalents":1,"unit":"g"}]'
              />
            </label>
            <label className="block">
              <span className="mb-1 block text-[11px] text-muted">步骤块（JSON 数组：kind / content）</span>
              <textarea
                value={blockText}
                onChange={(e) => { setBlockText(e.target.value); setDirty(true); }}
                rows={3}
                className="w-full rounded border border-line bg-surface px-2 py-1.5 font-mono text-[11px] outline-none focus:border-accent-line"
                placeholder='[{"kind":"text","content":"氮气保护下加热"}]'
              />
            </label>
          </>
        )}
        {err && <p className="text-[11.5px] text-red-600">{err}</p>}
      </div>
    </Dialog>
  );
}
