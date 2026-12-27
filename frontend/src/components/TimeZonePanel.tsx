import { useState } from "react";
import { Button } from "../ui";
import {
  TIMEZONE_PRESETS,
  displayTimeZone,
  formatTimestamp,
  hasExplicitTimeZone,
  setDisplayTimeZone,
} from "../timeutil";

/** 设置 → 显示：选择界面时间的显示时区（记录本身始终带 UTC 偏移存储）。 */
export default function TimeZonePanel() {
  const tz = displayTimeZone();
  const [custom, setCustom] = useState("");
  const [err, setErr] = useState<string | null>(null);

  const browserTz = Intl.DateTimeFormat().resolvedOptions().timeZone || "Asia/Shanghai";
  const sample = "2026-12-27T06:00+00:00"; // 固定时刻，便于对比不同时区

  const apply = (value: string) => {
    if (value && !formatTimestamp(sample, value.replace(/^"|"$/g, ""))) {
      setErr("不是有效的 IANA 时区名，例如 Asia/Shanghai、UTC、America/New_York");
      return;
    }
    setErr(null);
    setDisplayTimeZone(value.replace(/^"|"$/g, "").trim());
    // 时区是全局显示偏好，重载页面让详情、笔记块、版本和日历一次性同步
    window.location.reload();
  };

  return (
    <div className="space-y-4">
      <section>
        <h3 className="mb-2 text-[12px] font-medium">显示时区</h3>
        <p className="mb-3 text-[11.5px] leading-5 text-muted">
          记录时间以带时区偏移的 ISO 格式存储（如 <code className="font-mono">2026-12-27T14:56+08:00</code>），
          此处只改变界面与日历的显示时区，不改动已保存的数据。旧版无时区记录按本机时区解释。
        </p>
        <div className="flex flex-wrap items-center gap-2">
          <select
            value={TIMEZONE_PRESETS.some((p) => p.value === tz) ? tz : "__custom__"}
            onChange={(e) => {
              if (e.target.value !== "__custom__") apply(e.target.value);
            }}
            className="h-8 rounded-md border border-line bg-surface px-2 text-[12.5px] outline-none focus:border-accent-line"
          >
            {TIMEZONE_PRESETS.map((p) => (
              <option key={p.value} value={p.value}>
                {p.label}
                {p.value === "" ? ` (${browserTz})` : ""}
              </option>
            ))}
            {!TIMEZONE_PRESETS.some((p) => p.value === tz) && (
              <option value="__custom__">自定义：{tz}</option>
            )}
          </select>
          <Button onClick={() => apply("")} disabled={!hasExplicitTimeZone()}>
            跟随浏览器
          </Button>
        </div>
        <div className="mt-3 flex items-center gap-2">
          <input
            value={custom}
            onChange={(e) => setCustom(e.target.value)}
            placeholder="自定义 IANA 时区，如 Europe/Berlin"
            className="h-8 w-64 rounded-md border border-line px-2 text-[12px] outline-none focus:border-accent-line"
          />
          <Button onClick={() => apply(custom.trim())} disabled={!custom.trim()}>
            应用自定义
          </Button>
        </div>
        {err && <div className="mt-2 text-[11.5px] text-red-600">{err}</div>}
        <div className="mt-3 rounded-md border border-line bg-canvas px-3 py-2 text-[11.5px] text-muted">
          当前时区 <span className="font-medium text-ink">{tz || browserTz}</span> ·
          示例时刻显示为 {formatTimestamp(sample, tz || browserTz)}
        </div>
      </section>
    </div>
  );
}
