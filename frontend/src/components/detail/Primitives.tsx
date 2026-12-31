import { api } from "../../api";
import { formatTimestamp } from "../../timeutil";
import { Beaker, FileText, ImageIcon, Lock, Table2 } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import type { ReactNode } from "react";

export function Badges({ chip, code, locked }: { chip: string; code: string | null; locked: boolean }) {
  return (
    <div className="flex items-center gap-2">
      <span className="rounded-md bg-accent-soft px-1.5 py-0.5 text-[10.5px] font-medium text-accent ring-1 ring-accent-line">
        {chip}
      </span>
      {code && <span className="font-mono text-[11.5px] text-muted">{code}</span>}
      {locked && (
        <span className="flex items-center gap-1 rounded-md bg-canvas px-1.5 py-0.5 text-[10.5px] text-muted ring-1 ring-line">
          <Lock size={10} />
          已定稿
        </span>
      )}
    </div>
  );
}

export function Meta({ path, updated }: { path?: string; updated?: string | null }) {
  return (
    <div className="mt-1 flex flex-wrap items-center gap-1.5 text-[11.5px] text-muted">
      {path && <span>{path}</span>}
      {path && <span className="text-line">·</span>}
      <span>更新 {formatTimestamp(updated) || "—"}</span>
    </div>
  );
}

export function Card({
  title,
  extra,
  children,
  className = "",
  bodyClassName = "p-4",
  actions,
}: {
  title?: string;
  extra?: string;
  children: ReactNode;
  className?: string;
  bodyClassName?: string;
  actions?: ReactNode;
}) {
  return (
    <section className={"rounded-xl border border-line bg-surface " + className}>
      {title && (
        <header className="flex items-center gap-2 border-b border-line/70 px-4 py-2.5">
          <h2 className="shrink-0 whitespace-nowrap text-[12px] font-medium text-ink">{title}</h2>
          {extra && <span className="ml-auto truncate text-[10.5px] text-faint">{extra}</span>}
          {actions}
        </header>
      )}
      <div className={bodyClassName}>{children}</div>
    </section>
  );
}

export function Field({
  label,
  value,
  mono = false,
  strong = false,
}: {
  label: string;
  value: string | null | undefined;
  mono?: boolean;
  strong?: boolean;
}) {
  return (
    <>
      <dt className="text-[11.5px] leading-5 text-faint">{label}</dt>
      <dd
        className={
          "min-w-0 break-words leading-5 " +
          (mono ? "font-mono text-[11.5px] " : "text-[12.5px] ") +
          (strong ? "font-medium text-accent" : "text-ink")
        }
      >
        {value || <span className="text-faint">—</span>}
      </dd>
    </>
  );
}

/** 内联编辑字段：点击值就地改，回车/失焦保存，Esc 取消（药剂安全/合规字段专用）。 */
export function InlineField({
  label, value, sid, field, options, kind = "text", locked, onSaved, mono = false,
  onEditingChange,
}: {
  label: string;
  value: string | null | number | undefined;
  sid: number;
  field: string;
  options?: string[];
  kind?: "text" | "select" | "check";
  locked: boolean;
  onSaved: () => void;
  mono?: boolean;
  onEditingChange?: (editing: boolean) => void;
}) {
  const [editing, setEditing] = useState(false);
  useEffect(() => { onEditingChange?.(editing); }, [editing, onEditingChange]);
  const [draft, setDraft] = useState(value == null ? "" : String(value));
  const [saving, setSaving] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const ref = useRef<HTMLInputElement | HTMLSelectElement>(null);

  useEffect(() => {
    if (editing && ref.current) {
      ref.current.focus();
      if (ref.current instanceof HTMLInputElement) ref.current.select();
    }
  }, [editing]);

  const commit = async (v: string) => {
    const orig = value == null ? "" : String(value);
    if (v === orig) { setEditing(false); return; }
    setSaving(true);
    setErr(null);
    try {
      let payload: unknown;
      if (kind === "check") payload = { [field]: v === "1" ? 1 : 0 };
      else payload = { [field]: v.trim() || null };
      await api.patchSample(sid, payload as Record<string, unknown>);
      setEditing(false);          // 成功后才关闭，失败保留输入让用户重试
      onSaved();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "保存失败");
    } finally {
      setSaving(false);
    }
  };

  const display = kind === "check"
    ? (value === 1 || value === "1" ? "是" : value === 0 || value === "0" ? "否" : null)
    : (value == null || value === "" ? null : String(value));

  return (
    <>
      <dt className="text-[11.5px] leading-5 text-faint">{label}</dt>
      <dd className={"min-w-0 break-words leading-5 " + (mono ? "font-mono text-[11.5px] " : "text-[12.5px] ")}>
        {editing ? (
          kind === "select" ? (
            <select
              ref={ref as React.RefObject<HTMLSelectElement>}
              value={draft}
              onChange={(e) => { setDraft(e.target.value); void commit(e.target.value); }}
              onKeyDown={(e) => { if (e.key === "Escape") setEditing(false); }}
              className="w-full rounded border border-accent bg-surface px-1.5 py-0.5 text-[12px] text-ink outline-none"
            >
              <option value="">—</option>
              {(options ?? []).map((o) => <option key={o} value={o}>{o}</option>)}
            </select>
          ) : kind === "check" ? (
            <input
              type="checkbox"
              checked={draft === "1"}
              onChange={(e) => { const v = e.target.checked ? "1" : "0"; setDraft(v); void commit(v); }}
              className="accent-accent"
            />
          ) : (
            <input
              ref={ref as React.RefObject<HTMLInputElement>}
              value={draft}
              onChange={(e) => setDraft(e.target.value)}
              onBlur={() => void commit(draft)}
              onKeyDown={(e) => {
                if (e.key === "Enter") { e.preventDefault(); void commit(draft); }
                if (e.key === "Escape") setEditing(false);
              }}
              className="w-full rounded border border-accent bg-surface px-1.5 py-0.5 text-[12px] text-ink outline-none"
            />
          )
        ) : (
          <button
            type="button"
            disabled={locked || saving}
            onClick={() => { setDraft(value == null ? "" : String(value)); setEditing(true); }}
            title={locked ? "已定稿，不能编辑" : "点击编辑"}
            className={
              "w-full rounded px-1 py-0.5 text-left hover:bg-accent-soft/60 disabled:cursor-default " +
              (saving ? "opacity-50" : "")
            }
          >
            {display || <span className="text-faint">—</span>}
            {!locked && <span className="ml-1 text-[9px] text-faint opacity-0 hover:opacity-100">✎</span>}
          </button>
        )}
        {err && <div className="mt-0.5 text-[11px] text-red-600" title={err}>保存失败，点值重试</div>}
      </dd>
    </>
  );
}

export function formatSize(bytes: number) {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${Math.round(bytes / 1024)} KB`;
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
}

export function iconFor(kind: string | null) {
  const k = (kind ?? "").toLowerCase();
  if (k === "nmr") return <Beaker size={13} strokeWidth={1.7} />;
  if (k === "图片") return <ImageIcon size={13} strokeWidth={1.7} />;
  if (k === "表格") return <Table2 size={13} strokeWidth={1.7} />;
  return <FileText size={13} strokeWidth={1.7} />;
}

export function FootNote({ text }: { text: string }) {
  return <div className="mt-5 text-center text-[10.5px] text-faint">{text}</div>;
}

export function Skeleton() {
  return (
    <div className="mx-auto max-w-[900px] animate-pulse">
      <div className="h-4 w-16 rounded bg-line" />
      <div className="mt-3 h-6 w-72 rounded bg-line" />
      <div className="mt-2 h-3 w-48 rounded bg-line/70" />
      <div className="mt-5 grid grid-cols-1 gap-4 @[600px]:grid-cols-[minmax(0,1fr)_280px]">
        <div className="h-[320px] rounded-xl bg-line/60" />
        <div className="h-[320px] rounded-xl bg-line/40" />
      </div>
      <div className="mt-4 h-24 rounded-xl bg-line/40" />
    </div>
  );
}
