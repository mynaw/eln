import { X } from "lucide-react";
import { useCallback, useEffect, useRef } from "react";
import type { ReactNode } from "react";

/**
 * 弹窗关闭守卫：保存中直接忽略；有未保存修改时先 window.confirm。
 * 由 Dialog 的 Esc / 遮罩 / ×，以及各编辑弹窗自己的「取消」按钮共用，
 * 保证绕开哪一种关闭方式都不会丢草稿或在保存途中把请求“关掉”。
 */
export function useGuardedDialogClose({
  dirty = false,
  busy = false,
  onClose,
}: {
  dirty?: boolean;
  busy?: boolean;
  onClose: () => void;
}) {
  const latest = useRef({ dirty, busy, onClose });
  latest.current = { dirty, busy, onClose };
  return useCallback(() => {
    const st = latest.current;
    if (st.busy) return;
    if (st.dirty && !window.confirm("有尚未保存的修改，确定关闭吗？")) return;
    st.onClose();
  }, []);
}

export function Dialog({
  title,
  subtitle,
  onClose,
  children,
  footer,
  width = "560px",
  dirty = false,
  busy = false,
  compact = false,
}: {
  title: string;
  subtitle?: string;
  onClose: () => void;
  children: ReactNode;
  footer?: ReactNode;
  width?: string;
  /** 有未保存修改：Esc / 遮罩 / × 关闭前弹确认（默认 false，不改变既有弹窗行为） */
  dirty?: boolean;
  /** 保存/请求进行中：禁止通过 Esc / 遮罩 / × 关闭 */
  busy?: boolean;
  /** 紧凑弹窗：更小的外边距/内边距，用于内容较大但需一屏显示完整的弹窗 */
  compact?: boolean;
}) {
  const rootRef = useRef<HTMLDivElement | null>(null);
  const requestClose = useGuardedDialogClose({ dirty, busy, onClose });

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return;
      // 支持嵌套弹窗（例如编辑反应时再打开反应模板）：只有最上层（DOM 最后）的弹窗响应 Esc
      const roots = document.querySelectorAll<HTMLElement>("[data-eln-dialog]");
      if (roots.length > 0 && roots[roots.length - 1] !== rootRef.current) return;
      e.stopPropagation();
      requestClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [requestClose]);

  return (
    <div
      ref={rootRef}
      data-eln-dialog="1"
      aria-busy={busy || undefined}
      className={`fixed inset-0 z-50 flex items-start justify-center overflow-y-auto bg-ink/25 ${
        compact ? "p-1.5" : "p-6"
      }`}
      onMouseDown={(e) => {
        if (e.target === e.currentTarget) requestClose();
      }}
    >
      <div
        className={`${compact ? "mt-0" : "mt-10"} w-full overflow-hidden rounded-xl border border-line bg-surface shadow-[0_18px_48px_rgba(16,24,40,0.18)]`}
        style={{ maxWidth: width }}
      >
        <header className={`flex items-start gap-3 border-b border-line ${compact ? "px-3 py-2" : "px-5 py-3.5"}`}>
          <div className="min-w-0">
            <h2 className="text-[14px] font-medium text-ink">{title}</h2>
            {subtitle && <p className="mt-0.5 truncate text-[11.5px] text-muted">{subtitle}</p>}
          </div>
          <button
            onClick={requestClose}
            disabled={busy}
            className="ml-auto rounded-md p-1 text-faint transition-colors hover:bg-canvas hover:text-ink disabled:cursor-not-allowed disabled:opacity-40"
            title={busy ? "正在保存，暂不能关闭" : "关闭"}
          >
            <X size={15} />
          </button>
        </header>
        <div className={compact ? "px-3 py-2" : "px-5 py-4"}>{children}</div>
        {footer && (
          <footer className={`flex items-center justify-end gap-2 border-t border-line bg-canvas/60 ${
            compact ? "px-3 py-1.5" : "px-5 py-3"
          }`}>
            {footer}
          </footer>
        )}
      </div>
    </div>
  );
}

export function Button({
  children,
  onClick,
  variant = "default",
  disabled = false,
  type = "button",
  title,
  testId,
  className = "",
}: {
  children: ReactNode;
  onClick?: () => void;
  variant?: "default" | "primary" | "ghost" | "danger";
  disabled?: boolean;
  type?: "button" | "submit";
  title?: string;
  testId?: string;
  className?: string;
}) {
  const styles = {
    default: "border border-line bg-surface text-ink hover:bg-canvas",
    primary: "border border-accent bg-accent text-white hover:bg-[#0b5f58]",
    ghost: "border border-transparent text-muted hover:bg-canvas hover:text-ink",
    danger: "border border-red-200 bg-red-50 text-red-700 hover:bg-red-100",
  }[variant];
  return (
    <button
      type={type}
      title={title}
      data-testid={testId}
      disabled={disabled}
      onClick={onClick}
      className={
        "inline-flex h-8 items-center justify-center gap-1.5 rounded-md px-3 text-[12px] transition-colors disabled:cursor-not-allowed disabled:opacity-50 " +
        styles +
        (className ? " " + className : "")
      }
    >
      {children}
    </button>
  );
}

export function TextField({
  label,
  value,
  onChange,
  placeholder,
  type = "text",
  hint,
  span = 1,
  autoFocus = false,
  disabled = false,
}: {
  label: string;
  value: string;
  onChange: (v: string) => void;
  placeholder?: string;
  type?: "text" | "number";
  hint?: string;
  span?: 1 | 2;
  autoFocus?: boolean;
  disabled?: boolean;
}) {
  return (
    <label className={"block " + (span === 2 ? "col-span-2" : "")}>
      <span className="mb-1 block text-[11.5px] text-muted">{label}</span>
      <input
        value={value}
        type={type}
        autoFocus={autoFocus}
        disabled={disabled}
        onChange={(e) => onChange(e.target.value)}
        placeholder={placeholder}
        className="h-8 w-full rounded-md border border-line bg-surface px-2.5 text-[12.5px] outline-none transition-colors placeholder:text-faint focus:border-accent-line disabled:bg-canvas"
      />
      {hint && <span className="mt-1 block text-[10.5px] text-faint">{hint}</span>}
    </label>
  );
}

export function TextArea({
  label,
  value,
  onChange,
  rows = 4,
  placeholder,
  hint,
  mono = false,
}: {
  label: string;
  value: string;
  onChange: (v: string) => void;
  rows?: number;
  placeholder?: string;
  hint?: string;
  mono?: boolean;
}) {
  return (
    <label className="col-span-2 block">
      <span className="mb-1 block text-[11.5px] text-muted">{label}</span>
      <textarea
        value={value}
        rows={rows}
        onChange={(e) => onChange(e.target.value)}
        placeholder={placeholder}
        className={
          "w-full resize-y rounded-md border border-line bg-surface px-2.5 py-2 text-[12.5px] leading-6 outline-none transition-colors placeholder:text-faint focus:border-accent-line " +
          (mono ? "font-mono text-[11.5px]" : "")
        }
      />
      {hint && <span className="mt-1 block text-[10.5px] text-faint">{hint}</span>}
    </label>
  );
}

export function SelectField({
  label,
  value,
  onChange,
  options,
  span = 1,
}: {
  label: string;
  value: string;
  onChange: (v: string) => void;
  options: { value: string; label: string }[];
  span?: 1 | 2;
}) {
  return (
    <label className={"block " + (span === 2 ? "col-span-2" : "")}>
      <span className="mb-1 block text-[11.5px] text-muted">{label}</span>
      <select
        value={value}
        onChange={(e) => onChange(e.target.value)}
        className="h-8 w-full rounded-md border border-line bg-surface px-2 text-[12.5px] outline-none focus:border-accent-line"
      >
        {options.map((o) => (
          <option key={o.value} value={o.value}>
            {o.label}
          </option>
        ))}
      </select>
    </label>
  );
}
