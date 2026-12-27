import { Check, Copy, FolderOpen, RefreshCw, ScrollText } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { openLogsFolder, readLogs } from "../api";
import { Button } from "../ui";

type LogName = "app" | "ui" | "fatal";
const FILES: { key: LogName; label: string; hint: string }[] = [
  { key: "app", label: "主日志", hint: "启动 / 慢请求 / 异常 / 前端错误" },
  { key: "ui", label: "界面心跳", hint: "页面是否渲染（白屏排查）" },
  { key: "fatal", label: "崩溃", hint: "解释器级崩溃栈" },
];

// 值得注意的关键事件：高亮显示，方便一眼看到「未响应」相关记录
const KEYWORDS = ["未响应", "白屏", "未捕获", "CRITICAL", "ERROR", "慢请求", "异常", "失败", "卡住", "没有响应"];
const isKey = (line: string) => KEYWORDS.some((k) => line.includes(k));

export default function LogPanel() {
  const [name, setName] = useState<LogName>("app");
  const [lines, setLines] = useState(200);
  const [data, setData] = useState<{ path: string; lines: string[]; size: number } | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [auto, setAuto] = useState(false);
  const [copied, setCopied] = useState(false);

  const load = useCallback(async () => {
    try {
      const r = await readLogs(name, lines);
      setData(r);
      setErr(null);
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    }
  }, [name, lines]);

  useEffect(() => { void load(); }, [load]);
  useEffect(() => {
    if (!auto) return;
    const t = window.setInterval(() => void load(), 5000);
    return () => window.clearInterval(t);
  }, [auto, load]);

  const copy = async () => {
    if (!data) return;
    try {
      await navigator.clipboard.writeText(data.lines.join("\n"));
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1500);
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    }
  };

  const openFolder = async () => {
    try { await openLogsFolder(); }
    catch (e) { setErr(e instanceof Error ? e.message : String(e)); }
  };

  return (
    <div className="space-y-3 text-[12.5px]">
      <p className="text-faint">
        记录启动、慢请求、异常和前端错误。遇到白屏 / 未响应时看这里：
        「界面心跳」有记录但「主日志」停在"开始消息循环"，说明页面加载卡住。
      </p>

      <div className="flex flex-wrap items-center gap-1.5">
        {FILES.map((f) => (
          <button
            key={f.key}
            onClick={() => setName(f.key)}
            title={f.hint}
            className={
              "rounded px-2 py-1 text-[11.5px] transition-colors " +
              (name === f.key
                ? "bg-accent-soft text-accent"
                : "border border-line text-muted hover:text-ink")
            }
          >
            {f.label}
          </button>
        ))}
        <select
          value={lines}
          onChange={(e) => setLines(Number(e.target.value))}
          className="h-7 rounded border border-line bg-surface px-1.5 text-[11px] outline-none"
          title="显示行数"
        >
          <option value={100}>100 行</option>
          <option value={200}>200 行</option>
          <option value={500}>500 行</option>
        </select>
        <label className="flex items-center gap-1 text-[11px] text-muted">
          <input type="checkbox" checked={auto} onChange={(e) => setAuto(e.target.checked)} />
          每 5 秒自动刷新
        </label>
        <button
          onClick={() => void load()}
          className="flex items-center gap-1 rounded border border-line px-2 py-1 text-[11px] text-muted hover:text-ink"
          title="刷新"
        >
          <RefreshCw size={11} /> 刷新
        </button>
      </div>

      {data && (
        <>
          <div className="flex items-center gap-2 text-[10.5px] text-faint">
            <ScrollText size={12} />
            <code className="break-all">{data.path}</code>
            <span>· {(data.size / 1024).toFixed(1)} KB</span>
          </div>
          <div className="h-[300px] overflow-auto rounded-md border border-line bg-[#fbfcfd] p-2 font-mono text-[10.5px] leading-[1.55]">
            {data.lines.length === 0 ? (
              <div className="text-faint">（空文件）</div>
            ) : (
              data.lines.map((line, i) => (
                <div
                  key={i}
                  className={
                    "whitespace-pre-wrap break-all " +
                    (isKey(line) ? "bg-amber-50 text-amber-900" : "text-ink/75")
                  }
                >
                  {line}
                </div>
              ))
            )}
          </div>
          <div className="flex items-center gap-2">
            <Button onClick={() => void copy()}>
              {copied ? <Check size={12} /> : <Copy size={12} />}
              {copied ? "已复制" : "复制全部"}
            </Button>
            <Button onClick={() => void openFolder()}>
              <FolderOpen size={12} /> 打开日志目录
            </Button>
          </div>
        </>
      )}
      {err && <p className="text-[11.5px] text-red-600">{err}</p>}
    </div>
  );
}
