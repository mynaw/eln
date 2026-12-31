import { useCallback, useEffect, useState } from "react";
import { RefreshCw, TriangleAlert } from "lucide-react";
import { inventoryAlerts, inventoryConsumption } from "../api";

export default function InventoryPanel() {
  const [alerts, setAlerts] = useState<Awaited<ReturnType<typeof inventoryAlerts>> | null>(null);
  const [logs, setLogs] = useState<Awaited<ReturnType<typeof inventoryConsumption>>["items"]>([]);
  const [err, setErr] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const [a, c] = await Promise.all([inventoryAlerts(30), inventoryConsumption()]);
      setAlerts(a); setLogs(c.items); setErr(null);
    } catch (e) {
      setErr(e instanceof Error ? e.message : "读取库存失败");
    }
  }, []);
  useEffect(() => { void load(); }, [load]);

  const total = alerts
    ? alerts.expired.length + alerts.expiring.length + alerts.low_stock.length + alerts.empty.length
    : 0;
  const fmt = (x: Record<string, unknown>) =>
    `${String(x.name ?? "")}${x.code ? ` (${x.code})` : ""} · ${x.amount ?? "—"} ${x.unit ?? "g"}`;

  return (
    <div className="space-y-3 text-[12px]">
      <div className="flex items-center gap-2">
        <span className={`rounded px-2 py-0.5 text-[11px] ${total ? "bg-amber-50 text-amber-800" : "bg-emerald-50 text-emerald-700"}`}>
          {total ? `${total} 条预警` : "库存状态正常"}
        </span>
        <button type="button" onClick={() => void load()}
          className="ml-auto flex items-center gap-1 rounded border border-line px-2 py-1 text-[11.5px] hover:bg-canvas">
          <RefreshCw size={11} /> 刷新
        </button>
      </div>
      {err && <div className="rounded border border-red-200 bg-red-50 px-2 py-1 text-red-700">{err}</div>}
      {alerts && (
        <div className="grid grid-cols-4 gap-2">
          {(["empty", "low_stock", "expired", "expiring"] as const).map((key) => (
            <div key={key} className="rounded-lg border border-line p-2">
              <div className="mb-1 flex items-center gap-1 text-[11px] font-medium text-muted">
                <TriangleAlert size={11} className="text-amber-600" />
                {key === "empty" ? "已耗尽" : key === "low_stock" ? "低于下限"
                  : key === "expired" ? "已过期" : "30 天内到期"}
              </div>
              {alerts[key].length === 0 ? (
                <div className="text-[10.5px] text-faint">无</div>
              ) : (
                <ul className="max-h-32 space-y-0.5 overflow-y-auto text-[11px]">
                  {alerts[key].map((x) => (
                    <li key={String(x.id)} title={fmt(x)} className="truncate">
                      {fmt(x)}
                      {x.days_left != null ? ` · ${Number(x.days_left) > 0 ? "+" : ""}${String(x.days_left)}天` : ""}
                    </li>
                  ))}
                </ul>
              )}
            </div>
          ))}
        </div>
      )}
      <div>
        <div className="mb-1 text-[11.5px] font-medium text-muted">最近消耗流水</div>
        <div className="max-h-48 overflow-y-auto rounded-lg border border-line">
          {logs.length === 0 ? (
            <div className="py-6 text-center text-[11px] text-faint">暂无消耗记录</div>
          ) : (
            <table className="w-full text-left text-[11px]">
              <thead className="sticky top-0 bg-canvas text-[10.5px] text-muted">
                <tr><th className="px-2 py-1 font-normal">时间</th><th className="px-2 py-1 font-normal">药剂</th>
                  <th className="px-2 py-1 font-normal">用量</th><th className="px-2 py-1 font-normal">扣减</th>
                  <th className="px-2 py-1 font-normal">备注</th></tr>
              </thead>
              <tbody>
                {logs.map((r) => (
                  <tr key={String(r.id)} className="border-t border-line/60">
                    <td className="whitespace-nowrap px-2 py-1 font-mono text-[10px] text-faint">
                      {new Date(String(r.created)).toLocaleString("zh-CN", { hour12: false })}
                    </td>
                    <td className="px-2 py-1">#{String(r.sample_id)}</td>
                    <td className="px-2 py-1">{String(r.amount)} {String(r.unit ?? "")}</td>
                    <td className="px-2 py-1">{r.deducted != null ? String(r.deducted) : "—"}</td>
                    <td className="max-w-[160px] truncate px-2 py-1 text-faint" title={String(r.note ?? "")}>
                      {String(r.note ?? "")}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
      </div>
    </div>
  );
}
