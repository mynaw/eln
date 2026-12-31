import type { LabelPreset } from "../api";

export const SIZE_PRESETS: { value: LabelPreset; label: string; note: string }[] = [
  { value: "brady-25x12", label: "25.4 × 12.7 mm", note: "1″×0.5″ 小标签" },
  { value: "brady-38x19", label: "38.1 × 19.05 mm", note: "1.5″×0.75″ 常用" },
  { value: "brady-50x25", label: "50 × 25 mm", note: "2″×1″ 大标签" },
  { value: "a4-3x8", label: "A4 整版 3 × 8", note: "63.5×33.9 mm，24 格/页" },
  { value: "custom", label: "自定义尺寸", note: "填宽 × 高（mm）" },
];

export const FIELDS: { key: string; label: string }[] = [
  { key: "code", label: "编号" },
  { key: "cas", label: "CAS" },
  { key: "formula", label: "分子式" },
  { key: "mw", label: "分子量" },
  { key: "purity", label: "纯度" },
  { key: "location", label: "存放位置" },
  { key: "date", label: "日期" },
  // 【临时隐藏 2026-12-30】标签码功能已注释
  // { key: "qr", label: "二维码（扫码定位）" },
  // { key: "barcode", label: "Code128 条码" },
];

export function SizePicker({
  value,
  onChange,
  customW,
  customH,
  onCustom,
}: {
  value: LabelPreset;
  onChange: (v: LabelPreset) => void;
  customW: number;
  customH: number;
  onCustom: (w: number, h: number) => void;
}) {
  return (
    <div className="space-y-2">
      <div className="grid grid-cols-2 gap-2">
        {SIZE_PRESETS.map((p) => (
          <button
            key={p.value}
            onClick={() => onChange(p.value)}
            className={
              "rounded-lg border px-3 py-2 text-left transition-colors " +
              (value === p.value
                ? "border-accent-line bg-accent-soft/60"
                : "border-line hover:border-accent-line hover:bg-canvas/60")
            }
          >
            <div className="text-[12.5px] font-medium">{p.label}</div>
            <div className="mt-0.5 text-[10.5px] text-faint">{p.note}</div>
          </button>
        ))}
      </div>
      {value === "custom" && (
        <div className="flex items-center gap-2 rounded-lg border border-line bg-canvas/50 px-3 py-2">
          <span className="text-[11.5px] text-muted">宽</span>
          <input
            type="number"
            min={10}
            max={210}
            step={0.5}
            value={customW}
            onChange={(e) => onCustom(Number(e.target.value) || 0, customH)}
            className="h-7 w-20 rounded-md border border-line bg-surface px-2 text-[12px] tabular-nums outline-none focus:border-accent-line"
          />
          <span className="text-[11.5px] text-muted">× 高</span>
          <input
            type="number"
            min={8}
            max={297}
            step={0.5}
            value={customH}
            onChange={(e) => onCustom(customW, Number(e.target.value) || 0)}
            className="h-7 w-20 rounded-md border border-line bg-surface px-2 text-[12px] tabular-nums outline-none focus:border-accent-line"
          />
          <span className="text-[11px] text-faint">mm（10–210 × 8–297）</span>
        </div>
      )}
    </div>
  );
}

export function FieldPicker({
  value,
  onToggle,
}: {
  value: string[];
  onToggle: (key: string) => void;
}) {
  return (
    <div className="grid grid-cols-3 gap-x-3 gap-y-1.5">
      {FIELDS.map((f) => (
        <label key={f.key} className="flex items-center gap-1.5 text-[12px]">
          <input
            type="checkbox"
            checked={value.includes(f.key)}
            onChange={() => onToggle(f.key)}
          />
          {f.label}
        </label>
      ))}
    </div>
  );
}
