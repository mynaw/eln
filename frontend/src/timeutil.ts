// 时区显示工具：解析带偏移 ISO 时间戳与历史无时区字符串，按目标时区格式化。
//
// 存储格式（2026-12-27 起）：`YYYY-MM-DDTHH:MM+08:00`（带 UTC 偏移，分钟精度）。
// 历史格式：`YYYY-MM-DD HH:MM[:SS]`（无时区，按浏览器本地时区解释）。
// 文件名时间戳（backup_YYYYMMDD_HHMMSS_* 等）与共享 CAS 缓存保持原格式，不走这里。

const STORAGE_KEY = "eln_display_tz";

export const TIMEZONE_PRESETS = [
  { value: "", label: "跟随浏览器" },
  { value: "Asia/Shanghai", label: "北京时间 (Asia/Shanghai)" },
  { value: "UTC", label: "协调世界时 (UTC)" },
  { value: "Asia/Tokyo", label: "东京 (Asia/Tokyo)" },
  { value: "Europe/London", label: "伦敦 (Europe/London)" },
  { value: "America/New_York", label: "纽约 (America/New_York)" },
  { value: "America/Los_Angeles", label: "洛杉矶 (America/Los_Angeles)" },
];

/** 当前显示时区：优先 localStorage 显式设置，否则浏览器时区。 */
export function displayTimeZone(): string {
  try {
    const saved = localStorage.getItem(STORAGE_KEY);
    if (saved !== null) return saved;
  } catch { /* 忽略隐私模式 */ }
  return Intl.DateTimeFormat().resolvedOptions().timeZone || "Asia/Shanghai";
}

/** 是否显式设置了显示时区（false = 跟随浏览器）。 */
export function hasExplicitTimeZone(): boolean {
  try {
    return !!localStorage.getItem(STORAGE_KEY);
  } catch {
    return false;
  }
}

export function setDisplayTimeZone(tz: string): void {
  try {
    if (tz) localStorage.setItem(STORAGE_KEY, tz);
    else localStorage.removeItem(STORAGE_KEY);
  } catch { /* 忽略 */ }
}

/** 时间戳 → epoch 毫秒；无法解析返回 null。 */
export function parseTimestamp(s?: string | null): number | null {
  const v = (s ?? "").trim();
  if (!v) return null;
  // 无偏移的旧格式按浏览器本地时区解析（把空格换成 T，不附加 Z）
  const hasOffset = /[zZ]$|[+-]\d{2}:?\d{2}$/.test(v);
  const iso = hasOffset ? v : v.replace(" ", "T");
  const ms = Date.parse(iso);
  return Number.isFinite(ms) ? ms : null;
}

/** 按显示时区格式化为 `YYYY-MM-DD HH:MM`；无效时间返回空串。 */
export function formatTimestamp(s?: string | null, tz: string = displayTimeZone()): string {
  const ms = parseTimestamp(s);
  if (ms === null) return "";
  try {
    const parts = new Intl.DateTimeFormat("en-CA", {
      timeZone: tz,
      year: "numeric", month: "2-digit", day: "2-digit",
      hour: "2-digit", minute: "2-digit", hourCycle: "h23",
    }).formatToParts(new Date(ms));
    const g = (t: string) => parts.find((p) => p.type === t)?.value ?? "";
    return `${g("year")}-${g("month")}-${g("day")} ${g("hour")}:${g("minute")}`;
  } catch {
    return "";
  }
}

/** 笔记块创建时间：按 22_ELN 样式显示「创建 YYYY-MM-D HH:MM」（日不补零，不可编辑）。 */
export function blockCreatedText(created?: string): string {
  const s = formatTimestamp(created);
  if (!s) return "";
  const [d, hm] = s.split(" ");
  const [y, m, day] = d.split("-");
  return `创建 ${y}-${m}-${Number(day)} ${hm}`;
}
