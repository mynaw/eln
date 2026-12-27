import { ChevronLeft, ChevronRight, FlaskConical, TestTube2 } from "lucide-react";
import { useEffect, useState } from "react";
import { api } from "../api";
import type { CalendarData } from "../api";
import { Button, Dialog } from "../ui";
import { displayTimeZone, formatTimestamp } from "../timeutil";

/** 日历：按月看这段日子记了哪些药剂/反应，点条目直接打开（对齐 22_ELN calwin）。 */
export default function CalendarDialog({
  onClose,
  onOpen,
}: {
  onClose: () => void;
  onOpen: (kind: "sample" | "reaction", id: number) => void;
}) {
  const tz = displayTimeZone();
  const todayYm = () => {
    const [y, m] = formatTimestamp(new Date().toISOString(), tz).slice(0, 7).split("-");
    return { y: Number(y), m: Number(m) };
  };
  const [ym, setYm] = useState(todayYm);
  const [data, setData] = useState<CalendarData | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [nonce, setNonce] = useState(0);

  useEffect(() => {
    const ac = new AbortController();
    setBusy(true);
    setErr(null);
    api.calendar(ym.y, ym.m, tz, ac.signal)
      .then((d) => {
        if (!ac.signal.aborted) setData(d);
      })
      .catch((e: unknown) => {
        if (ac.signal.aborted) return;
        if (e instanceof DOMException && e.name === "AbortError") return;
        // 失败不能伪装成空月：保留错误，由用户重试
        setErr(e instanceof Error ? e.message : String(e));
      })
      .finally(() => {
        if (!ac.signal.aborted) setBusy(false);
      });
    return () => ac.abort();
  }, [ym.y, ym.m, tz, nonce]);

  const goMonth = (next: { y: number; m: number }) => {
    if (next.y === ym.y && next.m === ym.m) {
      setNonce((v) => v + 1);
      return;
    }
    setData(null);
    setErr(null);
    setYm(next);
  };

  const step = (delta: number) => {
    const d = new Date(ym.y, ym.m - 1 + delta, 1);
    goMonth({ y: d.getFullYear(), m: d.getMonth() + 1 });
  };

  const cells: (number | null)[] = [];
  const firstDow = (new Date(ym.y, ym.m - 1, 1).getDay() + 6) % 7;   // 周一为首
  for (let i = 0; i < firstDow; i++) cells.push(null);
  const days = new Date(ym.y, ym.m, 0).getDate();
  for (let d = 1; d <= days; d++) cells.push(d);

  const open = (kind: "sample" | "reaction", id: number) => {
    onOpen(kind, id);
    onClose();
  };

  return (
    <Dialog
      title="日历"
      subtitle={`${ym.y} 年 ${ym.m} 月 · 按建记录那天归档点条目打开 · 时区 ${tz}`}
      onClose={onClose}
      width="880px"
      footer={
        <>
          <Button onClick={() => goMonth(todayYm())}>今天</Button>
          <Button onClick={onClose}>关闭</Button>
        </>
      }
    >
      <div className="mb-3 flex items-center gap-2">
        <button onClick={() => step(-1)} className="rounded border border-line p-1 text-muted hover:text-accent" title="上个月">
          <ChevronLeft size={14} />
        </button>
        <span className="min-w-[110px] text-center text-[13px] font-medium tabular-nums">{ym.y} 年 {ym.m} 月</span>
        <button onClick={() => step(1)} className="rounded border border-line p-1 text-muted hover:text-accent" title="下个月">
          <ChevronRight size={14} />
        </button>
        {busy && <span className="text-[11px] text-faint">载入中…</span>}
      </div>

      {err ? (
        <div role="alert" className="rounded-lg border border-amber-200 bg-amber-50 px-3 py-3 text-[12px] leading-5 text-amber-800">
          <div className="font-medium">日历加载失败</div>
          <div className="mt-0.5 break-all">{err}</div>
          <Button className="mt-2" onClick={() => setNonce((v) => v + 1)}>重试</Button>
        </div>
      ) : !data ? (
        <div className="rounded-lg border border-line bg-canvas/50 px-3 py-10 text-center text-[12px] text-faint">
          {busy ? "载入中…" : "暂无数据"}
        </div>
      ) : (
        <div className="grid grid-cols-7 gap-1">
          {["一", "二", "三", "四", "五", "六", "日"].map((w) => (
            <div key={w} className="pb-1 text-center text-[10.5px] text-faint">周{w}</div>
          ))}
          {cells.map((day, idx) => {
            if (day === null) return <div key={`e${idx}`} className="min-h-[74px] rounded bg-canvas/40" />;
            const key = `${ym.y}-${String(ym.m).padStart(2, "0")}-${String(day).padStart(2, "0")}`;
            const evs = data.events[key] ?? [];
            const today = formatTimestamp(new Date().toISOString(), tz).slice(0, 10);
            const isToday = key === today;
            return (
              <div key={key} className={`min-h-[74px] rounded border p-1 ${isToday ? "border-accent-line bg-accent-soft/40" : "border-line bg-surface"}`}>
                <div className={`mb-0.5 text-[10.5px] tabular-nums ${isToday ? "font-medium text-accent" : "text-faint"}`}>{day}</div>
                <div className="space-y-0.5">
                  {evs.slice(0, 3).map((e, i) => (
                    <button
                      key={`${e.kind}-${e.id}-${i}`}
                      onClick={() => open(e.kind, e.id)}
                      title={`${e.kind === "sample" ? "药剂" : "反应"}：${e.title}（${e.time}）`}
                      className="flex w-full items-center gap-0.5 truncate rounded bg-canvas px-1 py-0.5 text-left text-[10px] text-ink hover:bg-accent-soft"
                    >
                      {e.kind === "sample" ? <TestTube2 size={9} className="shrink-0 text-emerald-600" /> : <FlaskConical size={9} className="shrink-0 text-accent" />}
                      <span className="truncate">{e.title}</span>
                    </button>
                  ))}
                  {evs.length > 3 && <div className="text-[9.5px] text-faint">+{evs.length - 3} 条</div>}
                </div>
              </div>
            );
          })}
        </div>
      )}
    </Dialog>
  );
}
