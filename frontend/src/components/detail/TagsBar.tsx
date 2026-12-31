import { api } from "../../api";
import { Check, Loader2, Plus, X } from "lucide-react";
import { useEffect, useRef, useState } from "react";

export const TAG_PALETTE = [
  "#ef4444", "#f97316", "#eab308", "#22c55e", "#14b8a6",
  "#3b82f6", "#6366f1", "#a855f7", "#ec4899", "#64748b",
];

export type TagItem = { name: string; color: string };

export function parseTags(raw: string | null | undefined): TagItem[] {
  if (!raw) return [];
  try {
    const arr = JSON.parse(raw) as TagItem[];
    return Array.isArray(arr) ? arr.filter((t) => t && t.name) : [];
  } catch { return []; }
}

export function TagsBar({
  kind, id, raw, locked, onChanged,
}: {
  kind: "sample" | "reaction";
  id: number;
  raw: string | null | undefined;
  locked: boolean;
  onChanged: () => void;
}) {
  // 本地乐观副本 + 串行提交队列：快速连删 A、B 时，第二次提交基于第一次的乐观结果，
  // 不会再用 props 里旧的 [A,B] 把 B “复活”；请求按顺序逐个 PATCH 完整标签数组。
  const [tags, setTags] = useState<TagItem[]>(() => parseTags(raw));
  const [adding, setAdding] = useState(false);
  const [name, setName] = useState("");
  const [color, setColor] = useState(TAG_PALETTE[5]);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  // 可复用的已有标签（来自 /api/tags，按名字去重；同类记录的颜色优先）
  const [suggestions, setSuggestions] = useState<TagItem[]>([]);

  const tagsRef = useRef<TagItem[]>(parseTags(raw));
  const confirmedRef = useRef<TagItem[]>(parseTags(raw)); // 最近一次服务端确认/外部同步的状态
  const queueRef = useRef<TagItem[][]>([]);
  const busyRef = useRef(false);
  const mountedRef = useRef(true);
  const composingRef = useRef(false); // 中文输入法组词中：Enter/Esc 交给 IME，不提交/不取消
  const kindRef = useRef(kind);
  const idRef = useRef(id);
  const onChangedRef = useRef(onChanged);
  kindRef.current = kind;
  idRef.current = id;
  onChangedRef.current = onChanged;
  const recordKey = `${kind}:${id}`;
  const keyRef = useRef(recordKey);

  const setTagsBoth = (next: TagItem[]) => {
    tagsRef.current = next;
    setTags(next);
  };

  useEffect(() => {
    mountedRef.current = true;
    return () => { mountedRef.current = false; };
  }, []);

  // 记录切换时丢弃旧队列并重置；空闲时跟随父级刷新（raw 变化）同步服务端状态
  useEffect(() => {
    const next = parseTags(raw);
    if (keyRef.current !== recordKey) {
      keyRef.current = recordKey;
      queueRef.current = [];
      confirmedRef.current = next;
      setTagsBoth(next);
      setAdding(false);
      setName("");
      setError(null);
      return;
    }
    if (busyRef.current || queueRef.current.length) return;
    if (JSON.stringify(next) !== JSON.stringify(tagsRef.current)) {
      confirmedRef.current = next;
      setTagsBoth(next);
    }
  }, [recordKey, raw]);

  const drain = async () => {
    if (busyRef.current) return;
    busyRef.current = true;
    if (mountedRef.current) setBusy(true);
    let changed = false;
    try {
      while (queueRef.current.length) {
        const next = queueRef.current.shift() as TagItem[];
        const sendKey = keyRef.current;
        try {
          if (kindRef.current === "sample") await api.patchSample(idRef.current, { tags: next });
          else await api.patchReaction(idRef.current, { tags: next });
          // 期间切到了别的记录：这次结果属于旧记录，不再回写当前记录的状态
          if (keyRef.current !== sendKey) break;
          confirmedRef.current = next;
          changed = true;
        } catch (e) {
          if (keyRef.current !== sendKey) break;
          // 失败：丢弃尚未发送的队列，回退到最近一次确认状态，并保留可见错误
          queueRef.current = [];
          setTagsBoth(confirmedRef.current);
          if (mountedRef.current) setError(e instanceof Error ? e.message : String(e));
          break;
        }
      }
    } finally {
      busyRef.current = false;
      if (mountedRef.current) setBusy(false);
      if (changed) onChangedRef.current();
      // 队列里可能还有旧 drain 期间新排入的操作；继续串行消化
      if (queueRef.current.length) void drain();
    }
  };

  const enqueue = (next: TagItem[]) => {
    if (mountedRef.current) setError(null);
    setTagsBoth(next); // 乐观更新：后续点击/删除都基于最新本地状态
    queueRef.current.push(next);
    void drain();
  };

  const confirm = () => {
    if (composingRef.current) return;
    if (busyRef.current) return;
    const trimmed = name.trim();
    if (!trimmed) {
      setError("请先输入标签名，再选择颜色并点确定");
      return;
    }
    if (tagsRef.current.some((t) => t.name === trimmed)) {
      setError(`标签「${trimmed}」已存在`);
      return;
    }
    const next = [...tagsRef.current, { name: trimmed, color }];
    setAdding(false);
    setName("");
    setError(null);
    enqueue(next);
  };

  const loadSuggestions = () => {
    api.tags()
      .then((d) => {
        const prefer = kind === "sample" ? d.samples : d.reactions;
        const other = kind === "sample" ? d.reactions : d.samples;
        const m = new Map<string, string>();
        for (const t of [...(other || []), ...(prefer || [])]) {
          if (t && t.name) m.set(t.name, t.color);
        }
        setSuggestions([...m.entries()]
          .map(([n, c]) => ({ name: n, color: c }))
          .sort((a, b) => a.name.localeCompare(b.name, "zh")));
      })
      .catch(() => { /* 建议加载失败不影响手动输入 */ });
  };

  const openAdd = () => {
    setAdding(true);
    setError(null);
    loadSuggestions();
  };

  // 选择已有标签：直接沿用该标签颜色追加，不重复创建
  const addExisting = (t: TagItem) => {
    if (busyRef.current) return;
    if (tagsRef.current.some((x) => x.name === t.name)) {
      setError(`标签「${t.name}」已存在`);
      return;
    }
    setAdding(false);
    setName("");
    setError(null);
    setColor(t.color);
    enqueue([...tagsRef.current, { name: t.name, color: t.color }]);
  };

  const cancelAdd = () => {
    setAdding(false);
    setName("");
    setError(null);
  };

  const removeTag = (tagName: string) => {
    enqueue(tagsRef.current.filter((x) => x.name !== tagName));
  };

  // 已有标签建议：排除当前记录已带的，按输入内容实时筛选
  const present = new Set(tags.map((t) => t.name));
  const q = name.trim().toLowerCase();
  const suggestList = suggestions.filter(
    (s) => !present.has(s.name) && (!q || s.name.toLowerCase().includes(q)),
  );

  return (
    <div className="mt-1.5">
      <div className="flex flex-wrap items-center gap-1" aria-busy={busy || undefined}>
      {tags.map((t) => (
        <span
          key={t.name}
          className="inline-flex items-center gap-1 rounded-full border px-1.5 py-0.5 text-[10.5px] leading-none"
          style={{ borderColor: t.color + "66", backgroundColor: t.color + "18", color: t.color }}
        >
          {t.name}
          {!locked && (
            <button
              type="button"
              onClick={() => removeTag(t.name)}
              className="opacity-60 hover:opacity-100"
              title={`删除标签「${t.name}」`}
            >
              <X size={10} />
            </button>
          )}
        </span>
      ))}
      {!locked && !adding && (
        <button
          type="button"
          onClick={openAdd}
          disabled={busy}
          className="rounded-full border border-dashed border-line px-1.5 py-0.5 text-[10.5px] leading-none text-faint hover:border-accent-line hover:text-accent disabled:cursor-not-allowed disabled:opacity-40"
          title={busy ? "标签保存中，稍候再添加" : "添加标签"}
        >
          <Plus size={10} className="inline" /> 标签
        </button>
      )}
      {!locked && adding && (
        <span className="inline-flex min-w-max shrink-0 items-center gap-0.5 whitespace-nowrap rounded-full border border-line bg-surface px-1.5 py-1">
          <input
            autoFocus
            value={name}
            maxLength={24}
            onChange={(e) => {
              const v = e.target.value;
              setName(v);
              if (error) setError(null);
              // 输入的名称正好是已有标签时，沿用它的颜色
              const hit = suggestions.find((s) => s.name === v.trim());
              if (hit) setColor(hit.color);
            }}
            onCompositionStart={() => { composingRef.current = true; }}
            onCompositionEnd={() => { composingRef.current = false; }}
            onKeyDown={(e) => {
              // 中文 IME 组词时按 Enter 只是上屏，不能当作“确定”；Esc 也不应取消整个输入框
              if (e.nativeEvent.isComposing || composingRef.current || e.keyCode === 229) return;
              if (e.key === "Enter") { e.preventDefault(); confirm(); }
              else if (e.key === "Escape") cancelAdd();
            }}
            placeholder="标签名"
            className="w-16 bg-transparent text-[11px] outline-none"
          />
          {TAG_PALETTE.map((c) => (
            <button
              key={c}
              type="button"
              onClick={() => setColor(c)}
              aria-pressed={c === color}
              className={"h-3.5 w-3.5 shrink-0 rounded-full border-2 transition-transform hover:scale-110 " +
                (c === color ? "scale-110 border-ink ring-1 ring-ink ring-offset-1" : "border-transparent")}
              style={{ backgroundColor: c }}
              title={`选择颜色 ${c}${c === color ? "（已选）" : ""}`}
            />
          ))}
          <button
            type="button"
            onClick={confirm}
            disabled={busy}
            className="inline-flex h-5 w-5 shrink-0 items-center justify-center rounded bg-accent-soft text-accent hover:bg-accent/20 disabled:cursor-not-allowed disabled:opacity-40"
            title="确定"
          ><Check size={12} /></button>
          <button
            type="button"
            onClick={cancelAdd}
            className="inline-flex h-5 w-5 shrink-0 items-center justify-center rounded text-faint hover:bg-canvas"
            title="取消"
          ><X size={12} /></button>
        </span>
      )}
      {busy && (
        <span
          data-testid="tags-saving"
          className="inline-flex items-center gap-1 text-[10.5px] text-faint"
        >
          <Loader2 size={10} className="animate-spin" /> 保存中…
        </span>
      )}
      {error && <span className="text-[10.5px] text-red-600">{error}</span>}
      </div>
      {!locked && adding && suggestList.length > 0 && (
        <div className="mt-1 flex flex-wrap items-center gap-1" data-testid="tag-suggestions">
          <span className="text-[10.5px] text-faint">已有标签：</span>
          {suggestList.slice(0, 30).map((s) => (
            <button
              key={s.name}
              type="button"
              onClick={() => addExisting(s)}
              disabled={busy}
              title={`选择已有标签「${s.name}」`}
              className="inline-flex items-center rounded-full border px-1.5 py-0.5 text-[10.5px] leading-none hover:opacity-80 disabled:cursor-not-allowed disabled:opacity-40"
              style={{ borderColor: s.color + "66", backgroundColor: s.color + "18", color: s.color }}
            >
              {s.name}
            </button>
          ))}
          {suggestList.length > 30 && (
            <span className="text-[10.5px] text-faint">… 输入关键词可继续筛选</span>
          )}
        </div>
      )}
    </div>
  );
}
