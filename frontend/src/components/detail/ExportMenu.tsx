import { api, labelUrl, printPageUrl, viewTicketUrls } from "../../api";
import { Button } from "../../ui";
import { Download } from "lucide-react";
import { useEffect, useRef, useState, type CSSProperties } from "react";

export function ExportMenu({ kind, id }: { kind: "sample" | "reaction"; id: number }) {
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [saved, setSaved] = useState<{ filename: string; path: string } | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [viewUrls, setViewUrls] = useState<Record<string, string>>({});
  const anchor = useRef<HTMLSpanElement>(null);

  // 浮层固定定位并夹在视口内：既不被详情栏 overflow-y-auto 裁切，也不越出窗口边缘
  const floatStyle = (width: number): CSSProperties => {
    const rect = anchor.current?.getBoundingClientRect();
    if (!rect) return { left: 8, top: 8 };
    return {
      left: Math.max(8, Math.min(rect.left, window.innerWidth - width - 8)),
      top: Math.min(rect.bottom + 4, Math.max(8, window.innerHeight - 120)),
    };
  };

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setOpen(false);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open]);

  // 打印页 / 标签 PDF 在桌面壳会在系统浏览器新标签打开，需预取短时票据
  useEffect(() => {
    if (!open) return;
    let alive = true;
    const refresh = () => {
      void viewTicketUrls([printPageUrl(kind, id), labelUrl(kind, id)]).then((m) => {
        if (alive) setViewUrls(m);
      });
    };
    refresh();
    // 菜单可能长时间停留；提前续期并在窗口重新获得焦点时刷新票据。
    const timer = window.setInterval(refresh, 240_000);
    const onFocus = () => refresh();
    window.addEventListener("focus", onFocus);
    return () => {
      alive = false;
      window.clearInterval(timer);
      window.removeEventListener("focus", onFocus);
    };
  }, [open, kind, id]);

  // 后端直接写 exports/ 并回传路径：WebView2 里 <a download> 经常没反应
  const doExport = async (fmt: string) => {
    setBusy(true);
    setErr(null);
    setSaved(null);
    try {
      const r = await api.saveExport({ fmt, kind, oid: id });
      setSaved({ filename: r.filename, path: r.path });
      setOpen(false);
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="relative">
      <span ref={anchor} className="inline-block">
        <Button onClick={() => setOpen((v) => !v)} disabled={busy}>
          <Download size={12} />
          {busy ? "导出中…" : "导出"}
        </Button>
      </span>
      {saved && (
        <div style={floatStyle(288)}
          className="fixed z-50 w-72 rounded-md border border-emerald-200 bg-emerald-50 p-2.5 text-[11px] text-emerald-900 shadow-lg">
          <div className="mb-1 font-medium">已导出并保存到：</div>
          <code className="block break-all rounded bg-white/70 px-1.5 py-1 font-mono text-[10px]">{saved.path}</code>
          <div className="mt-1.5 flex gap-2">
            <button
              onClick={() => { void api.openExportsFolder(); setSaved(null); }}
              className="text-accent hover:underline"
            >
              打开所在文件夹
            </button>
            <button onClick={() => setSaved(null)} className="ml-auto text-faint hover:text-ink">
              关闭
            </button>
          </div>
        </div>
      )}
      {err && (
        <div style={floatStyle(256)}
          className="fixed z-50 w-64 rounded-md border border-red-200 bg-red-50 p-2 text-[11px] text-red-700 shadow-lg">
          {err}
          <button onClick={() => setErr(null)} className="ml-2 underline">关闭</button>
        </div>
      )}
      {open && (
        <>
          <div className="fixed inset-0 z-40" onClick={() => setOpen(false)} />
          {/* 固定定位并夹在视口内，避免被父容器 overflow 裁切 */}
          <div style={floatStyle(128)}
            className="fixed z-50 w-32 overflow-hidden rounded-lg border border-line bg-surface shadow-lg">
            {(["pdf", "docx", "md"] as const).map((fmt) => (
              <button
                key={fmt}
                disabled={busy}
                onClick={() => void doExport(fmt)}
                className="block w-full px-3 py-2 text-left text-[12px] text-ink hover:bg-canvas disabled:opacity-40"
              >
                {fmt === "md" ? "Markdown" : fmt.toUpperCase()}
              </button>
            ))}
            <a
              href={viewUrls[printPageUrl(kind, id)] || printPageUrl(kind, id)}
              target="_blank"
              rel="noreferrer"
              onClick={() => setOpen(false)}
              className="block border-t border-line px-3 py-2 text-[12px] text-ink hover:bg-canvas"
            >
              打印页（A4）
            </a>
            <a
              href={viewUrls[labelUrl(kind, id)] || labelUrl(kind, id)}
              target="_blank"
              rel="noreferrer"
              onClick={() => setOpen(false)}
              className="block px-3 py-2 text-[12px] text-ink hover:bg-canvas"
            >
              标签 PDF
            </a>
          </div>
        </>
      )}
    </div>
  );
}

// 预设色板：三原色 + 常用色，覆盖大多数标注场景
