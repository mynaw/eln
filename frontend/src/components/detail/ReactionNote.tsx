import { api } from "../../api";
import { useEffect, useRef, useState } from "react";

/**
 * 反应详情「关键信息」卡片底部的备注块。
 *
 * 卡片下方剩余区域全部属于备注：点击任意空白处即可进入编辑，
 * 输入框随内容自动增高（用多少显示多少），失焦 / Ctrl+Enter 保存，Esc 取消。
 */
export function ReactionNote({
  rid,
  value,
  locked,
  onSaved,
  onEditingChange,
}: {
  rid: number;
  value: string;
  locked: boolean;
  onSaved: () => void;
  onEditingChange?: (editing: boolean) => void;
}) {
  const [editing, setEditing] = useState(false);
  const [saved, setSaved] = useState(value ?? "");
  const [draft, setDraft] = useState(value ?? "");
  const [saving, setSaving] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const ref = useRef<HTMLTextAreaElement | null>(null);
  const busyRef = useRef(false);
  const lastSavedRef = useRef((value ?? "").trim());

  // 外部值变化（切换记录 / 对话框保存 / 刷新详情）
  useEffect(() => {
    const v = value ?? "";
    setSaved(v);
    lastSavedRef.current = v.trim();
  }, [value]);

  useEffect(() => {
    if (!editing) setDraft(value ?? "");
  }, [value, editing]);

  useEffect(() => {
    onEditingChange?.(editing);
  }, [editing, onEditingChange]);

  useEffect(() => () => { onEditingChange?.(false); }, [onEditingChange]);

  // 进入编辑：聚焦并把光标放到末尾
  useEffect(() => {
    if (!editing) return;
    const el = ref.current;
    if (!el) return;
    el.focus();
    const len = el.value.length;
    try { el.setSelectionRange(len, len); } catch { /* 忽略 */ }
  }, [editing]);

  // 随内容自动调整高度（用多少显示多少）
  useEffect(() => {
    if (!editing) return;
    const el = ref.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${el.scrollHeight}px`;
  }, [editing, draft]);

  const startEdit = () => {
    if (locked || saving) return;
    setDraft(saved);
    setErr(null);
    setEditing(true);
  };

  const cancel = () => {
    setDraft(saved);
    setErr(null);
    setEditing(false);
  };

  const commit = async () => {
    if (busyRef.current) return;
    const next = draft.trim();
    if (next === lastSavedRef.current) {
      setEditing(false);
      setDraft(saved);
      setErr(null);
      return;
    }
    busyRef.current = true;
    setSaving(true);
    setErr(null);
    try {
      await api.patchReaction(rid, { note: next });
      lastSavedRef.current = next;
      setSaved(next);
      setDraft(next);
      setEditing(false);
      onSaved();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "保存失败");
    } finally {
      busyRef.current = false;
      setSaving(false);
    }
  };

  const handleMouseDown = (e: React.MouseEvent<HTMLDivElement>) => {
    if (locked) return;
    if (editing) {
      if (e.target !== ref.current) {
        e.preventDefault();
        const el = ref.current;
        if (el) {
          el.focus();
          try { el.setSelectionRange(el.value.length, el.value.length); } catch { /* 忽略 */ }
        }
      }
      return;
    }
    e.preventDefault();
    startEdit();
  };

  const shown = (saved ?? "").trim();

  return (
    <div className="mt-3 flex min-h-0 flex-1 flex-col border-t border-line/70 pt-2.5">
      <div className="flex items-center justify-between">
        <span className="text-[11.5px] leading-5 text-faint">备注</span>
        <span className="text-[10.5px] leading-5 text-faint" data-testid="reaction-note-hint">
          {saving ? "保存中…" : editing ? "Ctrl+Enter 保存 · Esc 取消" : locked ? "" : "点击编辑"}
        </span>
      </div>
      <div
        data-testid="reaction-note"
        onMouseDown={handleMouseDown}
        className={
          "relative -mx-1 mt-0.5 flex min-h-0 flex-1 flex-col rounded px-1 " +
          (locked ? "" : "cursor-text transition-colors hover:bg-canvas/70")
        }
      >
        {editing ? (
          <textarea
            ref={ref}
            data-testid="reaction-note-input"
            aria-label="备注"
            rows={1}
            value={draft}
            onChange={(e) => {
              setDraft(e.target.value);
              if (err) setErr(null);
            }}
            onBlur={() => void commit()}
            onKeyDown={(e) => {
              if ((e.ctrlKey || e.metaKey) && e.key === "Enter") {
                e.preventDefault();
                void commit();
              } else if (e.key === "Escape") {
                e.preventDefault();
                cancel();
              }
            }}
            placeholder="填写备注…"
            className="w-full resize-none overflow-hidden rounded bg-transparent py-0.5 text-[12.5px] leading-6 text-ink outline-none placeholder:text-faint"
          />
        ) : shown ? (
          <div className="whitespace-pre-wrap break-words py-0.5 text-[12.5px] leading-6 text-ink/90">
            {saved}
          </div>
        ) : (
          <div className="py-0.5 text-[12px] leading-6 text-faint">
            {locked ? "—" : "点击填写备注…"}
          </div>
        )}
        {err && (
          <div className="mt-0.5 text-[11px] text-red-600" title={err}>
            保存失败：{err}（点击可重试）
          </div>
        )}
      </div>
    </div>
  );
}
