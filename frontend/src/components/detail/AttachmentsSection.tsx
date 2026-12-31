import { attachmentUrl, viewTicketUrls } from "../../api";
import type { Attachment } from "../../api";
import { Card, formatSize, iconFor } from "./Primitives";
import { AlertTriangle, ExternalLink, Paperclip, Upload, X } from "lucide-react";
import { useEffect, useState } from "react";

export function AttachmentsSection({
  items,
  locked,
  onPick,
  onRemove,
}: {
  items: Attachment[];
  locked: boolean;
  onPick: () => void;
  onRemove: (aid: number, title: string) => void;
}) {
  const idsKey = items.filter((a) => a.exists).map((a) => a.id).join(",");
  const [ticketUrls, setTicketUrls] = useState<Record<string, string>>({});

  // 桌面壳里点附件会在系统浏览器新标签打开：预先为附件链接换取短时票据，
  // 这样点击时仍是原生 <a target="_blank">，不会被弹窗拦截器挡下。
  useEffect(() => {
    const ids = idsKey ? idsKey.split(",").map(Number) : [];
    if (!ids.length) {
      setTicketUrls({});
      return;
    }
    let alive = true;
    const refresh = () => {
      void viewTicketUrls(ids.map(attachmentUrl)).then((map) => {
        if (alive && Object.keys(map).length) setTicketUrls(map);
      });
    };
    refresh();
    // 票据 TTL 5 分钟；详情页可能长时间打开，必须提前续期并在回到页面时刷新，
    // 否则账户模式桌面壳里点击旧链接会被外部浏览器 401（2026-12-30 复审）。
    const timer = window.setInterval(refresh, 240_000);
    const onFocus = () => refresh();
    const onVisible = () => { if (document.visibilityState === "visible") refresh(); };
    window.addEventListener("focus", onFocus);
    document.addEventListener("visibilitychange", onVisible);
    return () => {
      alive = false;
      window.clearInterval(timer);
      window.removeEventListener("focus", onFocus);
      document.removeEventListener("visibilitychange", onVisible);
    };
  }, [idsKey]);

  const href = (id: number) => ticketUrls[attachmentUrl(id)] || attachmentUrl(id);

  return (
    <Card
      title="附件"
      extra={items.length ? `${items.length} 个` : undefined}
      className="mt-4"
      actions={
        !locked ? (
          <button
            onClick={onPick}
            className="ml-1 flex items-center gap-0.5 rounded px-1 py-0.5 text-[11px] text-accent hover:bg-accent-soft"
          >
            <Upload size={12} />
            添加文件
          </button>
        ) : null
      }
    >
      {items.length === 0 ? (
        <div className="flex items-center gap-2 text-[12px] text-faint">
          <Paperclip size={13} strokeWidth={1.6} />
          还没有附件
        </div>
      ) : (
        <ul className="divide-y divide-line/60">
          {items.map((a) => (
            <li key={a.id} className="flex items-center gap-3 py-2 first:pt-0 last:pb-0">
              <span className="flex h-7 w-7 shrink-0 items-center justify-center rounded-md bg-canvas text-muted">
                {iconFor(a.kind)}
              </span>
              <div className="min-w-0 flex-1">
                <a
                  href={href(a.id)}
                  target="_blank"
                  rel="noreferrer"
                  className="block truncate text-[12.5px] text-accent hover:underline"
                >
                  {a.title || a.filename}
                </a>
                <div className="truncate font-mono text-[10px] text-faint" title={a.path ?? ""}>
                  {a.path}
                </div>
              </div>
              {!a.exists ? (
                <span className="flex shrink-0 items-center gap-1 text-[10.5px] text-amber-700">
                  <AlertTriangle size={11} />
                  文件缺失
                </span>
              ) : null}
              <span className="shrink-0 text-right text-[10.5px] leading-4 text-faint">
                {a.kind}
                {a.size ? <div className="tabular-nums">{formatSize(a.size)}</div> : null}
              </span>
              {a.exists && (
                <a
                  href={href(a.id)}
                  target="_blank"
                  rel="noreferrer"
                  className="shrink-0 text-faint hover:text-accent"
                  title="打开"
                >
                  <ExternalLink size={13} />
                </a>
              )}
              {!locked && (
                <button
                  onClick={() => onRemove(a.id, a.title || a.filename)}
                  className="shrink-0 text-faint hover:text-red-600"
                  title="移除登记（不删文件）"
                >
                  <X size={13} />
                </button>
              )}
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}
